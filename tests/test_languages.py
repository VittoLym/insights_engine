import pytest

from scanner.languages import (
    CODE_EXTENSIONS, EXTRA_SIGNALS, LANGUAGES, detect_language, extra_signals,
    extract_function, fence_for, is_test_path,
)


def lang(name):
    return next(item for item in LANGUAGES if item.name == name)


def lines(text):
    return text.strip("\n").split("\n")


# ── detección ────────────────────────────────────────────────────────

@pytest.mark.parametrize("path, expected", [
    ("src/order.service.ts", "typescript"), ("web/App.tsx", "typescript"),
    ("lib/util.js", "javascript"), ("app/models.py", "python"), ("cmd/main.go", "go"),
    ("src/Order.java", "java"), ("src/Order.kt", "kotlin"), ("Orders/Service.cs", "csharp"),
    ("src/lib.rs", "rust"),
])
def test_language_is_detected_from_the_extension(path, expected):
    assert detect_language(path).name == expected


@pytest.mark.parametrize("path", ["README.md", "package.json", "docker-compose.yml", "Makefile", "logo.png"])
def test_non_code_files_have_no_language(path):
    assert detect_language(path) is None
    assert fence_for(path) == "text"


def test_fence_follows_the_language():
    assert fence_for("a/b.py") == "python" and fence_for("a/b.go") == "go"
    assert fence_for("a/b.ts") == "typescript"


def test_code_extensions_cover_every_language():
    assert {".ts", ".py", ".go", ".java", ".kt", ".cs", ".rs", ".js"} <= CODE_EXTENSIONS


# ── tests por convención de cada lenguaje ────────────────────────────

@pytest.mark.parametrize("path", [
    "src/order.service.spec.ts", "src/order.service.test.js", "test/order.e2e-spec.ts",
    "tests/test_models.py", "app/test_models.py", "app/models_test.py", "conftest.py",
    "pkg/handler_test.go", "src/test/java/com/acme/OrderTest.java", "src/OrderServiceTests.cs",
    "src/__tests__/button.tsx", "internal/testdata/sample.go", "src/mocks/client.ts",
])
def test_test_files_are_recognised(path):
    assert is_test_path(path)


@pytest.mark.parametrize("path", [
    "src/order.service.ts", "latest.ts", "app/contest.py", "app/attestation.py",
    "src/main/java/com/acme/OrderService.java", "pkg/handler.go", "src/Latest.cs", "app/models.py",
])
def test_production_files_are_not_tests(path):
    assert not is_test_path(path)


# ── firmas de función ────────────────────────────────────────────────

@pytest.mark.parametrize("name, line", [
    ("typescript", "  async create(dto: CreateOrderDto): Promise<Order> {"),
    ("typescript", "export async function handler(req, res) {"),
    ("typescript", "export const send = async (a: string): Promise<void> => {"),
    ("typescript", "  constructor(private readonly prisma: PrismaService) {"),
    ("python", "def charge(order):"), ("python", "    async def run(self, job):"),
    ("go", "func (s *Service) Charge(ctx context.Context, o Order) error {"), ("go", "func main() {"),
    ("java", "    public Map<String, Order> find(String id) {"),
    ("java", "    private static synchronized void flush() {"),
    ("csharp", "    public async Task<Order> CreateAsync(Order o)"),
    ("kotlin", "    suspend fun charge(order: Order): Receipt {"),
    ("rust", "pub async fn charge(order: &Order) -> Result<(), Error> {"),
])
def test_function_signatures_match(name, line):
    assert lang(name).function_re.search(line)


@pytest.mark.parametrize("name, line", [
    ("typescript", "    if (!session) {"), ("typescript", "  } else if (x) {"),
    ("typescript", "    for (const item of items) {"), ("typescript", "    this.logger.error('x', e);"),
    ("typescript", "    doSomething(a);"), ("typescript", "    } catch (error) {"),
    ("python", "    if x:"), ("python", "class Order:"),
    ("go", "    if err != nil {"), ("java", "    if (x > 0) {"), ("java", "        return build(a);"),
])
def test_control_flow_and_calls_are_not_functions(name, line):
    assert not lang(name).function_re.search(line)


# ── extracción de bloques ────────────────────────────────────────────

TS = lines('''
export class OrderService {
  async create(dto: CreateOrderDto) {
    const label = "}";
    try {
      return await this.prisma.$transaction(async (tx) => {
        return tx.order.create({ data: dto });
      });
    } catch (error) {
      throw error; // cierra con }
    }
  }

  async cancel(id: string) {
    return this.prisma.order.delete({ where: { id } });
  }
}
''')


def test_brace_block_ignores_braces_inside_strings_and_comments():
    start, block = extract_function(TS, 4, "svc.ts")
    assert start == 1
    assert block[0].strip().startswith("async create") and block[-1].strip() == "}"
    assert len(block) == 10
    assert all("cancel" not in line for line in block)


def test_brace_block_finds_the_enclosing_method_of_a_line():
    start, block = extract_function(TS, 13, "svc.ts")
    assert block[0].strip().startswith("async cancel") and len(block) == 3


GO = lines('''
func (s *Service) Charge(ctx context.Context, o Order) error {
    ctx, cancel := context.WithTimeout(ctx, 3*time.Second)
    defer cancel()
    if err := s.repo.Save(ctx, o); err != nil {
        return err
    }
    return nil
}

func other() {}
''')


def test_go_function_block():
    start, block = extract_function(GO, 3, "svc.go")
    assert start == 0 and len(block) == 8 and block[-1] == "}"


PY = lines('''
import asyncio


@retry(times=3)
@log_calls
async def charge(order,
                 gateway,
                 timeout=5):
    """Cobra una orden."""
    async def inner():
        await gateway.pay(order)

    await asyncio.wait_for(inner(), timeout)
    return True


def other():
    return 1
''')


def test_python_block_includes_decorators_multiline_signature_and_nested_function():
    start, block = extract_function(PY, 11, "svc.py")
    assert block[0] == "@retry(times=3)"
    assert block[-1].strip() == "return True"
    assert any("async def inner" in line for line in block)
    assert all("def other" not in line for line in block)


def test_python_block_stops_at_the_dedent():
    start, block = extract_function(PY, 13, "svc.py")
    assert block[-1].strip() == "return True"
    assert all("def other" not in line for line in block)


def test_blank_line_between_functions_belongs_to_none():
    assert extract_function(PY, 15, "svc.py") is None


def test_one_liner_and_last_function_are_found():
    assert extract_function(PY, 17, "svc.py")[1][0] == "def other():"
    assert extract_function(GO, 9, "svc.go") is not None


def test_none_for_unsupported_files_and_for_code_outside_functions():
    assert extract_function(["x"], 0, "README.md") is None
    assert extract_function(lines("const A = 1;\nconst B = 2;"), 1, "a.ts") is None


def test_interface_signatures_without_a_body_are_not_blocks():
    iface = lines("interface Repo {\n  find(id: string): Promise<Order>;\n  save(o: Order): Promise<void>;\n}")
    assert extract_function(iface, 1, "repo.ts") is None


def test_abstract_methods_without_a_body_are_not_blocks():
    src = lines("public abstract class Job {\n    public abstract void run();\n}")
    assert extract_function(src, 1, "Job.java") is None


def test_arrow_function_on_one_line_is_a_block():
    src = ["export const add = (a: number, b: number) => a + b;", "export const x = 1;"]
    assert extract_function(src, 0, "math.ts") == (0, [src[0]])


def test_python_signature_closing_paren_at_the_def_indent():
    src = lines("def f(\n    a,\n    b,\n):\n    x = a + b\n    return x\n\nVALUE = 1")
    start, block = extract_function(src, 4, "f.py")
    assert block[0] == "def f(" and block[-1].strip() == "return x"


# ── recorte ──────────────────────────────────────────────────────────

def test_long_brace_function_is_cut_with_balanced_braces():
    body = [f"  const v{i} = compute({i});" for i in range(80)]
    src = ["async function big() {"] + body + ["  return 1;", "}"]
    start, block = extract_function(src, 5, "big.ts", max_lines=30)
    assert len(block) <= 32
    text = "\n".join(block)
    assert text.count("{") == text.count("}") and "// ..." in text


def test_long_python_function_is_cut_with_a_comment():
    src = ["def big():"] + [f"    v{i} = compute({i})" for i in range(80)] + ["    return 1"]
    start, block = extract_function(src, 5, "big.py", max_lines=30)
    assert len(block) <= 31 and block[-1].strip() == "# ..."
    assert block[0] == "def big():"


# ── señales por lenguaje ─────────────────────────────────────────────

def test_every_language_with_extra_signals_covers_the_five_categories():
    categories = {"CONCURRENCY", "RESILIENCE", "EVENT_DRIVEN", "SECURITY_PITFALLS", "PERFORMANCE"}
    for name, per_category in EXTRA_SIGNALS.items():
        assert set(per_category) == categories, name
        assert all(per_category[c] for c in categories), name


def test_extra_signals_depend_on_the_file_language():
    assert "go func(" in extra_signals("svc/worker.go", "CONCURRENCY")
    assert "@transactional" in extra_signals("svc/Order.java", "CONCURRENCY")
    assert extra_signals("README.md", "CONCURRENCY") == []
    assert extra_signals("svc/order.ts", "CONCURRENCY") == []     # TS usa el CONCEPT_MAP base


def test_signals_are_lowercase_so_they_match_lowered_content():
    for per_category in EXTRA_SIGNALS.values():
        for signals in per_category.values():
            assert all(s == s.lower() for s in signals)