import notes
from notes import Notes, create_template, load_notes, parse_notes, project_name, resolve_note

SAMPLE = """# Scalable_ecommerce_api

Microservicios con NestJS. Lo más difícil fue el stock con pagos asíncronos.

## auth-user.guard.ts
Guardo la sesión en la base para revocar tokens al instante.

## order-service/src/payment.service.ts
Los pagos fallidos avisan por RabbitMQ.
"""


# ── nombre del proyecto ──────────────────────────────────────────────

def test_project_name_from_a_github_url():
    assert project_name("https://github.com/VittoLym/Scalable_ecommerce_api") == "Scalable_ecommerce_api"


def test_project_name_ignores_dot_git_and_trailing_slash():
    assert project_name("https://github.com/u/Mi_Repo.git/") == "Mi_Repo"
    assert project_name("https://github.com/u/Mi_Repo/") == "Mi_Repo"


def test_project_name_from_an_ssh_remote():
    assert project_name("git@github.com:u/otro-repo.git") == "otro-repo"


def test_project_name_from_local_paths_of_both_systems():
    assert project_name("/home/u/proyecto/") == "proyecto"
    assert project_name("C:\\code\\Mi Repo") == "Mi_Repo"


def test_project_name_is_always_a_safe_file_name():
    assert "/" not in project_name("https://github.com/u/a:b*c") and "*" not in project_name("https://github.com/u/a:b*c")
    assert project_name("") == "proyecto"


# ── leer el archivo ──────────────────────────────────────────────────

def test_the_general_note_is_what_comes_before_the_first_section():
    n = parse_notes(SAMPLE)
    assert n.general == "Microservicios con NestJS. Lo más difícil fue el stock con pagos asíncronos."


def test_the_title_line_is_not_part_of_the_note():
    assert "Scalable_ecommerce_api" not in parse_notes(SAMPLE).general


def test_each_file_section_is_kept_under_its_heading():
    n = parse_notes(SAMPLE)
    assert set(n.files) == {"auth-user.guard.ts", "order-service/src/payment.service.ts"}


def test_html_comments_are_ignored_so_the_template_is_empty():
    n = parse_notes(notes.TEMPLATE.format(project="X"))
    assert n.general == "" and n.files == {} and not n


def test_an_empty_section_is_dropped():
    assert parse_notes("# T\n\nGeneral.\n\n## vacio.ts\n\n## otro.ts\nTexto.\n").files == {"otro.ts": "Texto."}


def test_a_file_without_a_title_still_has_a_general_note():
    assert parse_notes("Solo una nota general.").general == "Solo una nota general."


def test_a_title_in_the_middle_of_the_text_is_content_not_a_title():
    assert "# Un subtítulo" in parse_notes("# T\n\nParte uno.\n# Un subtítulo\nParte dos.").general


def test_headings_are_normalised_backticks_case_and_backslashes():
    n = parse_notes("## `Guards\\Auth-User.Guard.ts`\nNota.\n")
    assert list(n.files) == ["guards/auth-user.guard.ts"]


def test_notes_are_capped_so_the_prompt_does_not_grow_without_limit():
    n = parse_notes("# T\n\n" + "x" * 5000 + "\n\n## a.ts\n" + "y" * 5000)
    assert len(n.general) <= notes.MAX_NOTE + 1 and len(n.files["a.ts"]) <= notes.MAX_NOTE + 1


def test_accents_and_symbols_survive():
    assert parse_notes("# T\n\nDecisión: usé ¿Redis? ✓").general == "Decisión: usé ¿Redis? ✓"


# ── qué nota recibe cada archivo ─────────────────────────────────────

def test_a_file_with_its_own_note_gets_the_general_note_plus_its_own():
    note = parse_notes(SAMPLE).for_file("order-service/src/guards/auth-user.guard.ts")
    assert note.startswith("Microservicios con NestJS")
    assert "Sobre este archivo (auth-user.guard.ts): Guardo la sesión" in note


def test_a_file_without_its_own_note_gets_only_the_general_one():
    note = parse_notes(SAMPLE).for_file("user-service/src/user.service.ts")
    assert note == "Microservicios con NestJS. Lo más difícil fue el stock con pagos asíncronos."


def test_the_note_of_another_file_never_leaks_into_this_one():
    note = parse_notes(SAMPLE).for_file("user-service/src/user.service.ts")
    assert "sesión" not in note and "RabbitMQ" not in note


def test_windows_paths_match_too():
    assert "Guardo la sesión" in parse_notes(SAMPLE).for_file("order-service\\src\\guards\\auth-user.guard.ts")


def test_a_path_heading_must_match_the_end_of_the_path():
    n = parse_notes(SAMPLE)
    assert "RabbitMQ" in n.for_file("order-service/src/payment.service.ts")
    assert "RabbitMQ" not in n.for_file("other-service/src/payment.service.ts")


def test_a_heading_only_matches_whole_file_names():
    n = parse_notes("# T\n\n## guard.ts\nNota.\n")
    assert n.for_file("src/auth-user.guard.ts") is None and n.for_file("src/guard.ts") == "Nota."


def test_matching_ignores_case():
    assert parse_notes("## Auth-User.Guard.ts\nNota.\n").for_file("SRC/auth-user.guard.TS") == "Nota."


def test_the_most_specific_heading_wins():
    n = parse_notes("## service.ts\nGenérica.\n\n## payment/service.ts\nEspecífica.\n")
    assert n.for_file("src/payment/service.ts") == "Específica."


def test_only_a_file_note_without_a_general_one_is_returned_as_is():
    assert parse_notes("## a.ts\nSolo del archivo.\n").for_file("x/a.ts") == "Solo del archivo."


def test_no_notes_at_all_gives_none():
    assert Notes().for_file("x/a.ts") is None


# ── prioridad de --note ──────────────────────────────────────────────

def test_the_command_line_note_wins_over_the_notes_file():
    assert resolve_note("Nota puntual", parse_notes(SAMPLE), "x/auth-user.guard.ts") == "Nota puntual"


def test_a_blank_command_line_note_falls_back_to_the_file():
    assert "Guardo la sesión" in resolve_note("   ", parse_notes(SAMPLE), "x/auth-user.guard.ts")
    assert "Guardo la sesión" in resolve_note(None, parse_notes(SAMPLE), "x/auth-user.guard.ts")


def test_without_any_note_the_result_is_none():
    assert resolve_note(None, Notes(), "x/a.ts") is None


# ── archivos en disco ────────────────────────────────────────────────

def test_a_missing_notes_file_is_simply_empty(tmp_path):
    assert not load_notes("NoExiste", base=str(tmp_path))


def test_notes_are_read_from_notes_slash_project_md(tmp_path):
    (tmp_path / "Mi_Repo.md").write_text(SAMPLE, encoding="utf-8")
    assert load_notes("Mi_Repo", base=str(tmp_path)).general.startswith("Microservicios")


def test_a_windows_editor_bom_does_not_break_the_title(tmp_path):
    (tmp_path / "R.md").write_bytes(b"\xef\xbb\xbf# R\n\nGeneral.\n")
    assert load_notes("R", base=str(tmp_path)).general == "General."


def test_the_template_is_created_once_and_never_overwritten(tmp_path):
    base = str(tmp_path / "notes")
    path, created = create_template("Mi_Repo", base=base)
    assert created is True and path.endswith("Mi_Repo.md")
    (tmp_path / "notes" / "Mi_Repo.md").write_text("MI TEXTO", encoding="utf-8")
    path2, created2 = create_template("Mi_Repo", base=base)
    assert created2 is False and (tmp_path / "notes" / "Mi_Repo.md").read_text(encoding="utf-8") == "MI TEXTO"


def test_a_freshly_created_template_loads_as_empty(tmp_path):
    create_template("Mi_Repo", base=str(tmp_path))
    assert not load_notes("Mi_Repo", base=str(tmp_path))


def test_only_the_very_first_title_line_is_dropped():
    assert parse_notes("# Uno\n# Dos\nTexto.").general == "# Dos\nTexto."
