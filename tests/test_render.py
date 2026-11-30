from render import trim_snippet_for_rayso

GUARD = """async findByToken(auth: string) {
    if (!auth?.startsWith('Bearer ')) {
      throw new UnauthorizedException('Token no proporcionado');
    }

    const token = auth.slice(7).trim();

    if (!token) {
      throw new UnauthorizedException('Token no proporcionado');
    }

    let payload: any;

    try {
      payload = await this.jwtService.verifyAsync(token, {
        secret: process.env.JWT_SECRET,
      });
    } catch {
      throw new UnauthorizedException('Token inválido o expirado');
    }

    if (!payload?.sub) {
      throw new UnauthorizedException('Token inválido');
    }

    const session = await this.prisma.userSession.findFirst({
      where: {
        token,
        userId: payload.sub,
        revokedAt: null,
      },
    });

    if (!session) {
      throw new UnauthorizedException('Sesión inválida o revocada');
    }

    return payload;
  }"""


def test_short_snippet_is_returned_untouched():
    assert trim_snippet_for_rayso(GUARD, max_lines=45) == GUARD


def test_long_snippet_is_cut_at_a_statement_boundary():
    out = trim_snippet_for_rayso(GUARD, max_lines=30)
    assert "// ..." in out
    assert out.rstrip().endswith("}")


def test_cut_snippet_has_balanced_braces():
    for limit in range(10, 39):
        out = trim_snippet_for_rayso(GUARD, max_lines=limit)
        assert out.count("{") == out.count("}"), f"llaves desbalanceadas con max_lines={limit}"


def test_cut_snippet_never_exceeds_the_limit_by_more_than_the_closing_lines():
    out = trim_snippet_for_rayso(GUARD, max_lines=30)
    assert len(out.split("\n")) <= 30 + 2


def test_first_line_is_preserved():
    assert trim_snippet_for_rayso(GUARD, max_lines=20).startswith("async findByToken")