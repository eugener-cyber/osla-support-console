"""Инварианты вывода `helm template` чарта консоли (docs/deploy-gitlab.md).

Читает манифесты из stdin. Без зависимостей: документы делятся по `---` и проверяются
по строкам, без разбора YAML. Код выхода 0 — нарушений нет, 1 — нарушения в stdout.
"""

from __future__ import annotations

import re
import sys

_NAME_RE = re.compile(r"^metadata:\n(?:  .*\n)*?  name: (\S+)", re.MULTILINE)
_KIND_RE = re.compile(r"^kind: (\S+)", re.MULTILINE)


def documents(manifests: str) -> list[tuple[str, str, str]]:
    """(kind, name, текст) каждого непустого документа."""
    docs = []
    for text in re.split(r"^---\s*$", manifests, flags=re.MULTILINE):
        kind, name = _KIND_RE.search(text), _NAME_RE.search(text)
        if kind and name:
            docs.append((kind.group(1), name.group(1), text))
    return docs


def problems(manifests: str) -> list[str]:
    docs = documents(manifests)
    found: list[str] = []

    def one(kind: str, suffix: str) -> str:
        texts = [t for k, n, t in docs if k == kind and n.endswith(suffix)]
        if len(texts) != 1:
            found.append(f"{kind} *{suffix}: ожидается ровно один, найдено {len(texts)}")
            return ""
        return texts[0]

    if any(kind == "Secret" for kind, _, _ in docs):
        found.append("чарт не должен создавать Secret: секреты в existingSecret")

    beat = one("Deployment", "-beat")
    if beat and ("\n  replicas: 1\n" not in beat or "type: Recreate" not in beat):
        found.append("beat: нужны replicas: 1 и strategy Recreate")

    job = one("Job", "-migrate")
    if job and ("-env-migrate\n" not in job or "secretRef:" not in job):
        found.append("Job миграций: нужны ConfigMap <release>-env-migrate и existingSecret")

    for suffix, hook in (("-env", False), ("-env-migrate", True)):
        cm = one("ConfigMap", suffix)
        if not cm:
            continue
        if ("helm.sh/hook:" in cm) != hook:
            found.append(f"ConfigMap *{suffix}: hook {'нужен' if hook else 'не нужен'}")
        hosts = re.search(r"^  ALLOWED_HOSTS: (.*)$", cm, re.MULTILINE)
        if not hosts or "[" in hosts.group(1):
            found.append(f"ConfigMap *{suffix}: ALLOWED_HOSTS — список через запятую")
        redis = re.search(r'^  REDIS_HOST: "(.*)"$', cm, re.MULTILINE)
        if not redis or not redis.group(1).startswith(("redis://", "rediss://")):
            found.append(f"ConfigMap *{suffix}: REDIS_HOST — URL redis://")

    for kind, name, text in docs:
        if kind not in {"Deployment", "Job"}:
            continue
        containers = len(re.findall(r"^ +image: ", text, re.MULTILINE))
        if text.count("readOnlyRootFilesystem: true") < containers or containers == 0:
            found.append(f"{kind} {name}: у каждого контейнера readOnlyRootFilesystem")
        if "runAsNonRoot: true" not in text:
            found.append(f"{kind} {name}: нужен runAsNonRoot")
    ui = one("Deployment", "-ui")
    if ui and ("fsGroup: 101" not in ui or "mountPath: /etc/nginx/conf.d" not in ui):
        found.append("ui: нужны fsGroup 101 и записываемый /etc/nginx/conf.d")
    return found


def main() -> int:
    found = problems(sys.stdin.read())
    for line in found:
        print(line)
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
