from scanner.audit import audit_post

SNIPPET = "const session = await this.prisma.userSession.findFirst({ where: { token, revokedAt: null } });"
NOTE = "Guardo la sesión en la base; me preocupa el costo por request."
FILE = "auth-user.guard.ts"


def audit(post, note=NOTE):
    return audit_post(post, SNIPPET, note, FILE)


def test_clean_post_has_no_warnings():
    assert audit("I check the userSession table on every request. Would a cache help?") == []


def test_flags_intent_that_the_note_does_not_state():
    warnings = audit("I am currently weighing whether to add a cache.")
    assert any("intención" in w for w in warnings)


def test_flags_numbers_missing_from_code_and_note():
    warnings = audit("Set a short TTL of 60 seconds.")
    assert any("60" in w for w in warnings)


def test_numbers_present_in_the_note_are_allowed():
    assert audit("It costs 3 queries.", note="Hago 3 queries por request") == []


def test_thread_numbering_is_not_flagged_as_a_number():
    assert audit("1/5 I check the table.\n2/5 Would a cache help?") == []


def test_flags_tools_that_are_not_in_the_snippet():
    warnings = audit("I could put Redis in front of it.")
    assert any("redis" in w for w in warnings)


def test_tool_present_in_the_snippet_is_allowed():
    assert audit_post("I send events over RabbitMQ.", "client.emit('x') // rabbitmq", None, "a.ts") == []