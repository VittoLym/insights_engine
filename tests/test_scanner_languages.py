import os

from scanner.languages import extract_function
from scanner.repo_scanner import analyze_repo

PYTHON = 'import asyncio\nfrom tenacity import retry, stop_after_attempt\nfrom django.db import transaction\n\n\nclass PaymentService:\n    def __init__(self, gateway, repo, cache):\n        self.gateway = gateway\n        self.repo = repo\n        self.cache = cache\n\n    @retry(stop=stop_after_attempt(3))\n    async def charge(self, order):\n        with transaction.atomic():\n            locked = self.repo.select_for_update().get(id=order.id)\n            if locked.status == "PAID":\n                return locked\n            try:\n                receipt = await asyncio.wait_for(self.gateway.pay(order), timeout=5)\n            except asyncio.TimeoutError:\n                raise PaymentTimeout(order.id)\n            locked.status = "PAID"\n            locked.save()\n            return receipt\n\n    async def charge_many(self, orders):\n        return await asyncio.gather(*(self.charge(o) for o in orders))\n'

GO = 'package pkg\n\nimport (\n\t"context"\n\t"sync"\n\t"time"\n)\n\ntype Worker struct {\n\tmu    sync.Mutex\n\tjobs  chan Job\n\tretry int\n}\n\nfunc (w *Worker) Process(ctx context.Context, job Job) error {\n\tctx, cancel := context.WithTimeout(ctx, 3*time.Second)\n\tdefer cancel()\n\tw.mu.Lock()\n\tdefer w.mu.Unlock()\n\tfor attempt := 0; attempt < w.retry; attempt++ {\n\t\tif err := job.Run(ctx); err == nil {\n\t\t\treturn nil\n\t\t}\n\t\ttime.Sleep(time.Duration(attempt) * 100 * time.Millisecond)\n\t}\n\treturn ErrExhausted\n}\n'

JAVA = 'package com.acme;\n\nimport org.springframework.transaction.annotation.Transactional;\nimport org.springframework.retry.annotation.Retryable;\nimport org.springframework.cache.annotation.Cacheable;\n\npublic class OrderService {\n    private final OrderRepository repository;\n    private final PaymentClient payments;\n\n    @Transactional\n    @Retryable(maxAttempts = 3)\n    public Order place(OrderRequest request) {\n        Order order = repository.save(new Order(request));\n        try {\n            payments.charge(order.getId(), request.getAmount());\n        } catch (TimeoutException e) {\n            throw new PaymentFailed(order.getId(), e);\n        }\n        return order;\n    }\n\n    @Cacheable("orders")\n    public Order find(String id) {\n        return repository.findById(id).orElseThrow();\n    }\n}\n'

FILES = {
    "app/payments.py": PYTHON,
    "pkg/worker.go": GO,
    "src/main/java/com/acme/OrderService.java": JAVA,
}
TESTS = {
    "tests/test_payments.py": PYTHON,
    "pkg/worker_test.go": GO,
    "src/test/java/com/acme/OrderServiceTest.java": JAVA,
}


def build_repo(tmp_path, files):
    for rel, content in files.items():
        path = tmp_path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    return tmp_path


def scanned(repo):
    return sorted(f["path"].replace("\\", "/") for f in analyze_repo(str(repo), top_n=20)["top_files"])


def test_python_go_and_java_files_are_scanned(tmp_path):
    repo = build_repo(tmp_path, FILES)
    assert scanned(repo) == sorted(FILES)


def test_tests_of_every_language_are_skipped(tmp_path):
    repo = build_repo(tmp_path, {**FILES, **TESTS})
    assert scanned(repo) == sorted(FILES)


def test_helpers_inside_test_folders_are_skipped(tmp_path):
    # su nombre no dice "test", pero viven en una carpeta de tests
    helpers = {
        "tests/helpers.py": PYTHON,
        "src/test/java/com/acme/Helpers.java": JAVA,
        "internal/testdata/sample.go": GO,
    }
    repo = build_repo(tmp_path, {**FILES, **helpers})
    assert scanned(repo) == sorted(FILES)


def test_non_code_files_are_ignored(tmp_path):
    repo = build_repo(tmp_path, {**FILES, "README.md": "# " + "x" * 300, "package.json": "{" + " " * 300 + "}"})
    assert scanned(repo) == sorted(FILES)


def keyword_line(source, keyword):
    lines = source.split("\n")
    return lines, next(i for i, line in enumerate(lines) if keyword in line)


def test_python_snippet_is_the_whole_decorated_method():
    lines, idx = keyword_line(PYTHON, "select_for_update")
    start, block = extract_function(lines, idx, "app/payments.py")
    assert block[0].startswith("    @retry") and block[-1].strip() == "return receipt"


def test_go_snippet_is_the_whole_function():
    lines, idx = keyword_line(GO, "WithTimeout")
    start, block = extract_function(lines, idx, "pkg/worker.go")
    assert block[0].startswith("func (w *Worker) Process") and block[-1] == "}"


def test_java_snippet_is_the_whole_method():
    lines, idx = keyword_line(JAVA, "payments.charge")
    start, block = extract_function(lines, idx, "src/main/java/com/acme/OrderService.java")
    assert block[0].strip().startswith("public Order place") and block[-1].strip() == "}"