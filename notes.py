"""Notas por proyecto: lo que sabés de cada repo y el modelo no puede saber.

notes/<repo>.md tiene dos partes:
  - lo que está antes del primer "## ": la nota GENERAL del proyecto (se usa en todos los kits)
  - cada "## archivo.ts": una nota de UN archivo (solo se usa en el kit que sale de ese archivo)
`--note` en la línea de comandos tiene prioridad sobre el archivo.
"""
import argparse
import os
import re
from dataclasses import dataclass, field

NOTES_DIR = "notes"
MAX_NOTE = 1500          # caracteres por nota: el modelo no necesita más y el prompt no se infla

TEMPLATE = """# {project}

<!-- Lo que escribas acá, antes del primer "##", es la nota GENERAL del proyecto:
     qué hace, el problema más difícil y qué decidiste y por qué. Una o dos frases alcanzan.
     Escribí solo cosas verdaderas y que puedas defender en una entrevista. -->

## nombre-del-archivo.ts
<!-- Nota de UN archivo. El título es el nombre del archivo (o el final de su ruta, por ejemplo
     guards/auth-user.guard.ts). Solo se usa en el kit que sale de ese archivo.
     Si no la necesitás, borrá este bloque entero. -->
"""


def project_name(repo):
    """'https://github.com/u/Mi_Repo.git' / 'git@github.com:u/Mi_Repo' / 'C:\\code\\Mi_Repo' -> 'Mi_Repo'"""
    repo = repo.strip().rstrip("/\\")
    if repo.endswith(".git"):
        repo = repo[:-4]
    name = re.split(r"[/\\:]", repo)[-1]
    return re.sub(r"[^\w.\-]", "_", name) or "proyecto"


def _clean(text):
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def _cap(text):
    return text if len(text) <= MAX_NOTE else text[:MAX_NOTE].rstrip() + "…"


def _normalize(heading):
    return heading.strip().strip("`").replace("\\", "/").lower()


@dataclass
class Notes:
    general: str = ""
    files: dict = field(default_factory=dict)

    def for_file(self, path):
        """La nota para el kit de este archivo: la del archivo + la general. None si no hay nada."""
        slashed = path.replace("\\", "/")
        norm = slashed.lower()
        matches = [h for h in self.files if norm == h or norm.endswith("/" + h)]
        file_note = self.files[max(matches, key=len)] if matches else ""
        if file_note and self.general:
            return f"{self.general}\n\nSobre este archivo ({slashed.rsplit('/', 1)[-1]}): {file_note}"
        return file_note or self.general or None

    def __bool__(self):
        return bool(self.general or self.files)


def parse_notes(text):
    text = re.sub(r"<!--.*?-->", "", text, flags=re.S)       # los comentarios de la plantilla no cuentan
    general, files, current, buffer, seen_title = [], {}, None, [], False

    def flush():
        body = _clean("\n".join(buffer))
        if current is None:
            general.append(body)
        elif body:
            files[_normalize(current)] = _cap(body)

    for line in text.splitlines():
        if line.startswith("## "):
            flush()
            current, buffer = line[3:], []
        elif line.startswith("# ") and current is None and not seen_title and not any(b.strip() for b in buffer):
            seen_title = True                                  # el título del archivo no es contenido
        else:
            buffer.append(line)
    flush()
    return Notes(general=_cap("\n".join(g for g in general if g)), files=files)


def notes_path(project, base=NOTES_DIR):
    return os.path.join(base, f"{project}.md")


def load_notes(project, base=NOTES_DIR):
    path = notes_path(project, base)
    if not os.path.exists(path):
        return Notes()
    with open(path, encoding="utf-8-sig") as f:
        return parse_notes(f.read())


def resolve_note(cli_note, notes, file_path):
    """`--note` manda; si no hay, las notas del proyecto para ese archivo."""
    if cli_note and cli_note.strip():
        return cli_note.strip()
    return notes.for_file(file_path)


def create_template(project, base=NOTES_DIR):
    """Crea notes/<project>.md si no existe. Devuelve (ruta, se_creó)."""
    path = notes_path(project, base)
    if os.path.exists(path):
        return path, False
    os.makedirs(base, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(TEMPLATE.format(project=project))
    return path, True


def main():
    ap = argparse.ArgumentParser(description="Crea el archivo de notas de un proyecto")
    ap.add_argument("--repo", required=True, help="la misma URL o ruta que le pasás a main.py")
    args = ap.parse_args()
    path, created = create_template(project_name(args.repo))
    print(("Creé " if created else "Ya existe ") + path)


if __name__ == "__main__":
    main()