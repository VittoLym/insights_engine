import pytest

from scanner.snippets import clean_snippet, extract_best_snippet, has_signal, score_block

TS = """export class OrderService {
  async list(userId: string) {
    const rows = await this.repo.find({ userId });
    const names = rows.map((r) => r.name);
    return names.filter(Boolean);
  }

  async place(dto: CreateOrderDto) {
    const lock = await this.redis.lock(`order:${dto.id}`);
    try {
      return await this.prisma.$transaction(async (tx) => {
        const stock = await tx.stock.findUnique({ where: { id: dto.productId } });
        if (!stock) {
          throw new ConflictException('no stock');
        }
        return tx.order.create({ data: dto });
      });
    } catch (error) {
      throw error;
    } finally {
      await lock.release();
    }
  }
}
"""

GO = """package pkg

func (w *Worker) Process(ctx context.Context, job Job) error {
	ctx, cancel := context.WithTimeout(ctx, 3*time.Second)
	defer cancel()
	w.mu.Lock()
	defer w.mu.Unlock()
	for attempt := 0; attempt < w.retry; attempt++ {
		if err := job.Run(ctx); err == nil {
			return nil
		}
	}
	return ErrExhausted
}

func (w *Worker) Name() string {
	return w.name
}
"""

PY = """class PaymentService:
    def describe(self):
        return "payments"

    @retry(stop=stop_after_attempt(3))
    async def charge(self, order):
        with transaction.atomic():
            locked = self.repo.select_for_update().get(id=order.id)
            try:
                receipt = await asyncio.wait_for(self.gateway.pay(order), timeout=5)
            except asyncio.TimeoutError:
                raise PaymentTimeout(order.id)
            locked.status = "PAID"
            return receipt
"""


def test_typescript_picks_the_method_with_the_engineering_signals():
    snippet = extract_best_snippet(TS, [], "order.service.ts", verbose=False)
    assert "async place" in snippet and "async list" not in snippet
    assert snippet.rstrip().endswith("}")


def test_typescript_methods_without_a_modifier_are_candidates():
    src = ("class A {\n  findAll(userId: string) {\n    const hit = this.cache.get(userId);\n"
           "    if (hit) return hit;\n    return this.redis.fetch(userId);\n  }\n}\n")
    snippet = extract_best_snippet(src, [], "a.ts", verbose=False)
    assert snippet and "findAll" in snippet


def test_go_methods_with_a_receiver_are_found():
    snippet = extract_best_snippet(GO, [], "worker.go", verbose=False)
    assert snippet.startswith("func (w *Worker) Process") and "Name()" not in snippet


def test_python_snippet_includes_the_decorator_and_stops_at_the_end_of_the_method():
    snippet = extract_best_snippet(PY, [], "payments.py", verbose=False)
    assert snippet.startswith("@retry") and snippet.endswith("return receipt")
    assert "describe" not in snippet


def test_unsupported_files_and_files_without_functions_return_none():
    assert extract_best_snippet("# titulo\ntexto", [], "README.md", verbose=False) is None
    assert extract_best_snippet("const A = 1;\nconst B = 2;\n", [], "a.ts", verbose=False) is None


def test_long_functions_are_cut_with_balanced_braces():
    body = "\n".join(f"    const v{i} = await this.cache.get({i});" for i in range(120))
    src = f"class A {{\n  async big() {{\n    try {{\n{body}\n    }} catch (e) {{ throw e; }}\n  }}\n}}\n"
    snippet = extract_best_snippet(src, [], "a.ts", verbose=False)
    assert snippet.count("{") == snippet.count("}") and len(snippet.split("\n")) <= 48


# ── puntuación ───────────────────────────────────────────────────────

PLAIN = ["function a() {", "  const x = 1;", "  const y = 2;", "  return x + y;", "}"]


def with_words(words):
    return PLAIN[:2] + [f"  const w = '{words}';"] + PLAIN[2:]


def test_innocent_words_do_not_add_points():
    base = score_block(with_words("hello"))
    for words in ["company many findMany", "block prevent entry", "registry hashtag industry"]:
        assert score_block(with_words(words)) == base, words


def test_real_signals_add_points():
    assert score_block(with_words("retry timeout transaction")) > score_block(with_words("hello")) + 60


def test_a_real_any_type_is_penalised():
    assert score_block(with_words("hello") + ["let p: any;"]) < score_block(with_words("hello") + ["let p: string;"])


def test_python_bare_except_is_penalised():
    block = ["def f():", "    try:", "        run()", "    except:", "        pass"]
    assert score_block(block) < score_block(["def f():", "    try:", "        run()", "    except ValueError:", "        pass"])


def test_debug_logging_is_penalised_and_removed_from_the_output():
    block = ["async function a() {", "  console.log('x');", "  await b();", "  return 1;", "}"]
    assert score_block(block) < score_block([l.replace("console.log('x')", "log('x')") for l in block])
    assert all("console.log" not in l for l in clean_snippet(block))


def test_work_comments_are_removed_from_the_output():
    cleaned = clean_snippet(["x = 1", "# TODO arreglar esto", "// FIXME luego", "y = 2"])
    assert cleaned == ["x = 1", "y = 2"]


# ── señales como palabras ────────────────────────────────────────────

@pytest.mark.parametrize("content, signal, expected", [
    ("this.lock.acquire()", "lock", True), ("an invalid block of text", "lock", False),
    ("the author wrote this", "auth", True),        # prefijo: por eso las señales son más específicas
    ("the author wrote this", "authenticat", False),
    ("await this.prisma.$transaction(", "transaction", True),
    ("@Transactional\npublic void x()", "@transactional", True),
    ("this.cached = true", "cache", True), ("prevent the error", "event", False),
    ("go func() { run() }()", "go func(", True), ("EVENTS list", "event", True),
])
def test_signals_match_words_not_the_middle_of_words(content, signal, expected):
    assert has_signal(content, signal) is expected