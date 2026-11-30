import os

import pytest

import scanner.repo_scanner
from scanner.repo_scanner import analyze_repo, audit_seniority, score_file_complexity

SERVICE = """import { Injectable } from '@nestjs/common';

@Injectable()
export class OrderService {
  constructor(private readonly prisma: PrismaService, private readonly redis: RedisService) {}

  async create(dto: CreateOrderDto) {
    const lock = await this.redis.lock(`order:${dto.id}`);
    try {
      return await this.prisma.$transaction(async (tx) => {
        const stock = await tx.stock.findUnique({ where: { id: dto.productId } });
        if (!stock || stock.quantity < dto.quantity) {
          throw new ConflictException('insufficient stock');
        }
        return Promise.all([
          tx.stock.update({ where: { id: stock.id }, data: { quantity: { decrement: dto.quantity } } }),
          tx.order.create({ data: dto }),
        ]);
      });
    } catch (error) {
      this.logger.error('order failed', error);
      throw error;
    } finally {
      await lock.release();
    }
  }

  async cancel(id: string) {
    const order = await this.prisma.order.findUnique({ where: { id } });
    if (!order) {
      throw new NotFoundException('order not found');
    }
    if (order.status === 'PAID') {
      throw new ConflictException('cannot cancel a paid order');
    }
    return this.prisma.order.update({ where: { id }, data: { status: 'CANCELLED' } });
  }

  async findAll(userId: string) {
    return this.prisma.order.findMany({ where: { userId }, orderBy: { createdAt: 'desc' } });
  }

  async retry(id: string, attempts = 3) {
    for (let i = 0; i < attempts; i++) {
      try {
        return await this.cancel(id);
      } catch (error) {
        await new Promise((resolve) => setTimeout(resolve, 100 * 2 ** i));
      }
    }
    throw new RequestTimeoutException('timeout after retries');
  }
}
"""


def write(base, rel, content=SERVICE):
    path = base / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


def scanned_paths(repo):
    return [f["path"].replace("\\", "/") for f in analyze_repo(str(repo), top_n=20)["top_files"]]


def score(name, content=SERVICE):
    return score_file_complexity(name, content)["score"]


# ── nombres de archivo ───────────────────────────────────────────────

def test_name_tokens_split_dots_dashes_and_camel_case():
    assert {"user", "repository", "service", "spec", "ts"} <= repo_scanner._name_tokens("UserRepository.service.spec.ts")
    assert {"auth", "user", "guard"} <= repo_scanner._name_tokens("auth-user.guard.ts")


def test_latest_and_contest_are_not_test_files():
    assert not (repo_scanner._name_tokens("latest.ts") & repo_scanner.TEST_TOKENS)
    assert not (repo_scanner._name_tokens("contest.service.ts") & repo_scanner.TEST_TOKENS)


def test_a_spec_file_scores_below_the_service_it_tests():
    assert score("order.service.spec.ts") < score("order.service.ts")


def test_a_dto_scores_below_a_service():
    assert score("create-order.dto.ts") < score("order.service.ts")


# ── señales de código ────────────────────────────────────────────────

def test_the_word_company_is_not_penalised_as_any():
    assert score("a.service.ts", SERVICE.replace("order", "company")) == \
           score("a.service.ts", SERVICE.replace("order", "cmpny"))


def test_a_real_any_type_is_penalised():
    assert score("a.service.ts", SERVICE + "\nlet payload: any;\n") < score("a.service.ts", SERVICE + "\nlet payload: string;\n")


def test_logic_and_login_do_not_count_as_logging():
    with_words = SERVICE + "\nconst logic = 1; const login = 2;\n"
    without = SERVICE + "\nconst xx = 1; const yy = 2;\n"
    assert score("a.service.ts", with_words) == score("a.service.ts", without)


# ── recorrido del repo ───────────────────────────────────────────────

def test_the_service_is_selected(tmp_path):
    write(tmp_path, "order-service/src/order.service.ts")
    assert "order-service/src/order.service.ts" in scanned_paths(tmp_path)


def test_spec_and_test_files_are_never_selected(tmp_path):
    write(tmp_path, "src/order.service.ts")
    write(tmp_path, "src/order.service.spec.ts")
    write(tmp_path, "src/payment.service.test.ts")
    write(tmp_path, "test/order.e2e-spec.ts")
    paths = scanned_paths(tmp_path)
    assert paths == ["src/order.service.ts"]


def test_node_modules_is_ignored(tmp_path):
    write(tmp_path, "src/order.service.ts")
    write(tmp_path, "node_modules/lib/other.service.ts")
    assert all("node_modules" not in p for p in scanned_paths(tmp_path))


def test_symlinks_are_not_followed(tmp_path):
    outside = write(tmp_path, "outside/secret.service.ts")
    repo = tmp_path / "repo"
    write(repo, "src/order.service.ts")
    try:
        os.symlink(outside, repo / "src" / "link.service.ts")
    except (OSError, NotImplementedError):
        pytest.skip("este sistema no permite crear symlinks")
    assert all("link.service" not in p for p in scanned_paths(repo))


def test_empty_repo_returns_no_files(tmp_path):
    assert scanned_paths(tmp_path) == []


# ── auditoría ────────────────────────────────────────────────────────

def test_audit_returns_points_rank_and_details():
    points, rank, details = audit_seniority({"top_files": [{"content": SERVICE, "score": 90}]})
    assert isinstance(points, int) and isinstance(rank, str) and isinstance(details, list)


@pytest.mark.xfail(reason="límite conocido: la auditoría cuenta menciones de palabras, no uso real (Fase 3)")
def test_keywords_in_a_comment_do_not_make_a_staff_engineer():
    comment = "// idempotency circuit breaker outbox saga dead letter two-phase optimistic lock event cache retry timeout rollback"
    _, rank, _ = audit_seniority({"top_files": [{"content": comment, "score": 10}]})
    assert "Staff" not in rank