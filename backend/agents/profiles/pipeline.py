"""Per-school state machine, idempotent export, evidence and old-profile diff.

Directory layout (all isolated from existing runs)::

    <state>/cache/                 revision-keyed gate cache
    <state>/schools/<QID>/         turn cache, source binding, status
    <public>/v1/<release>/<QID>.json
    <evidence>/<release>/<QID>.json
    <evidence>/<release>/run-status.json
    <evidence>/<release>/comparison/<QID>.md

A valid trilingual document is atomically switched into ``public`` only after
schema, key-parity, Markdown and cross-language token checks pass. Blocked and
failed schools keep their last exported file (if any) untouched.
"""

from __future__ import annotations

import hashlib
import json
import os
import time
from pathlib import Path

from . import LOCALES, SCHEMA_VERSION
from .generate import (
    PROTOCOL_VERSION,
    FactVerificationError,
    TurnCache,
    run_school_generation,
)
from .roster import Roster
from .sanitize import (
    LABELS,
    ValidationError,
    invariant_tokens,
    numeric_render_variant_allowed,
    validate_profile,
)
from .session import ProfileSession, SessionError, SettlementPending, check_evidence
from .sources import CachedSources, GateClient, MissingPage


def now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def json_bytes(obj, *, sort_keys: bool = True) -> bytes:
    # Serialize once to UTF-8 bytes.  Path.write_text() would translate "\n"
    # to CRLF on Windows while hash calculations use the encoded LF body.
    body = json.dumps(obj, ensure_ascii=False, indent=2, sort_keys=sort_keys) + "\n"
    return body.encode("utf-8")


def write_json(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json_bytes(obj)
    if path.is_file() and path.read_bytes() == payload:
        return  # no duplicate write on unchanged rerun
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(payload)
    os.replace(tmp, path)


def sha256_bytes(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def sha256_file(path: Path) -> str:
    return sha256_bytes(path.read_bytes())


def _as_decimal(token: str):
    from decimal import Decimal, InvalidOperation

    try:
        return Decimal(str(token).replace(",", ""))
    except (InvalidOperation, ValueError):
        return None


def _numeric_variant_allowed(extra: str, locked_numbers: list[str]) -> bool:
    return numeric_render_variant_allowed(extra, locked_numbers)


class SchoolPipeline:
    def __init__(
        self,
        roster: Roster,
        *,
        state_dir: Path,
        public_root: Path,
        evidence_root: Path,
        session_factory,
        cache_dir: Path | None = None,
        replay: bool = False,
        primary_overrides: dict[str, str] | None = None,
        old_site_dir: Path | None = None,
        release: str | None = None,
    ):
        self.roster = roster
        self.release = release or roster.release
        self.state = Path(state_dir)
        self.public_root = Path(public_root)
        self.evidence_root = Path(evidence_root)
        self.session_factory = session_factory
        self.replay = replay
        self.overrides = primary_overrides or {}
        self.old_site_dir = Path(old_site_dir) if old_site_dir else None
        self.sources = CachedSources(
            cache_dir or (self.state / "cache"), client=None if replay else GateClient(), replay=replay
        )

    # -- paths -------------------------------------------------------------

    def school_dir(self, qid: str) -> Path:
        return self.state / "schools" / qid

    def public_path(self, qid: str) -> Path:
        return self.public_root / "school-profiles" / "v1" / self.release / f"{qid}.json"

    def evidence_path(self, qid: str) -> Path:
        return self.evidence_root / self.release / f"{qid}.json"

    def status_path(self) -> Path:
        return self.evidence_root / self.release / "run-status.json"

    # -- source binding ----------------------------------------------------

    def fetch_pages(self, qid: str) -> tuple[dict[str, dict], dict, list[dict]]:
        primary = self.roster.primary_language(qid, self.overrides)
        links = self.sources.sitelinks(qid)
        wanted = list(dict.fromkeys((primary, "en", "ja")))
        pages: dict[str, dict] = {}
        gaps: list[dict] = []
        binding = {
            "qid": qid,
            "primary_language": primary,
            "generation": PROTOCOL_VERSION,
            "sitelinks": {k: links.get(k) for k in wanted},
            "titles_by_locale": {k: links.get(k) for k in LOCALES},
        }
        for lang in wanted:
            title = links.get(lang)
            if not title:
                gaps.append({"field": f"page.{lang}", "reason": "missing_sitelink"})
                continue
            try:
                page = self.sources.get(qid, lang, title)
            except MissingPage as exc:
                gaps.append({"field": f"page.{lang}", "reason": "missing_page", "detail": str(exc)[:200]})
                continue
            if page.qid != qid or page.language != lang:
                raise MissingPage(f"{qid}: mismatched identity for {lang}")
            pages[lang] = {
                "language": page.language,
                "title": page.title,
                "revision_id": page.revision_id,
                "page_id": page.page_id,
                "retrieved_at": page.retrieved_at,
                "timestamp": page.timestamp,
                "wikitext": page.wikitext,
                "sha256": page.sha256,
                "url": page.url,
                "from_cache": page.from_cache,
            }
        if "en" not in pages:
            raise MissingPage(f"{qid}: English page unavailable; cannot satisfy contract")
        if primary != "en" and primary not in pages:
            gaps.append(
                {
                    "field": "primary_language",
                    "reason": "primary_unavailable_fell_back_to_en",
                    "primary": primary,
                }
            )
        binding["revisions"] = {k: v["revision_id"] for k, v in pages.items()}
        binding["sha256"] = {k: v["sha256"] for k, v in pages.items()}
        return pages, binding, gaps

    # -- one school --------------------------------------------------------

    def run_school(self, qid: str, *, force: bool = False) -> dict:
        if qid not in self.roster.eligible:
            return {"qid": qid, "status": "blocked", "issues": [{"code": "not_eligible"}]}

        sdir = self.school_dir(qid)
        sdir.mkdir(parents=True, exist_ok=True)
        status_file = sdir / "status.json"
        prior = json.loads(status_file.read_text(encoding="utf-8")) if status_file.is_file() else {}

        try:
            pages, binding, source_gaps = self.fetch_pages(qid)
        except MissingPage as exc:
            binding = {"qid": qid, "primary_language": self.roster.primary_language(qid, self.overrides)}
            source_hash = hashlib.sha256(json.dumps(binding, sort_keys=True).encode()).hexdigest()
            issue = [{"code": "missing-required-page", "detail": str(exc)[:200]}]
            return self._blocked(
                qid,
                sdir,
                status_file,
                binding,
                source_hash,
                "no-source",
                issue,
                [{"field": "pages", "reason": str(exc)[:200]}],
            )
        source_hash = hashlib.sha256(json.dumps(binding, sort_keys=True).encode()).hexdigest()
        source = sdir / "source.json"
        if source.exists() and json.loads(source.read_bytes()) != binding:
            archive = sdir / "revisions" / hashlib.sha256(source.read_bytes()).hexdigest()
            archive.mkdir(parents=True, exist_ok=True)
            for entry in [*sdir.glob("turn-*.json"), source]:
                existing = archive / entry.name
                if existing.exists() and existing.read_bytes() != entry.read_bytes():
                    raise ValueError("frozen source collision")
                entry.replace(existing)
        write_json(source, binding)

        # Idempotent skip: same revisions + previously exported valid doc.
        pub = self.public_path(qid)
        if (
            not force
            and prior.get("status") == "exported"
            and prior.get("source_hash") == source_hash
            and pub.is_file()
            and self.evidence_path(qid).is_file()
            and json.loads(self.evidence_path(qid).read_bytes()).get("public_sha256") == sha256_file(pub)
        ):
            check_evidence(json.loads(self.evidence_path(qid).read_bytes()))
            return {"qid": qid, "status": "exported", "skipped": True, "public": str(pub)}

        names = {"zh": self.roster.name(qid, "zh"), "en": self.roster.name(qid, "en")}
        cache = TurnCache(sdir)
        session = self.session_factory()

        if isinstance(session, ProfileSession):
            session.bind(qid, binding["primary_language"], binding["revisions"], source_hash)
            if (
                prior.get("status") in ("running", "failed")
                and prior.get("executor") != "harness"
                and prior.get("source_hash", source_hash) == source_hash
            ):
                session.legacy = hashlib.sha256(status_file.read_bytes()).hexdigest()
        try:
            result = run_school_generation(
                qid,
                names,
                binding["primary_language"],
                pages,
                cache,
                session,
                locale_titles=binding.get("titles_by_locale"),
            )
        except SettlementPending as exc:
            record = dict(
                qid=qid,
                status="awaiting_settlement",
                pending_key=exc.key,
                source_hash=source_hash,
                executor="harness",
                updated_at=now_iso(),
            )
            write_json(status_file, record)
            return record
        except (ValidationError, FactVerificationError) as exc:
            issues = getattr(exc, "issues", [{"code": str(exc)[:200]}])
            return self._blocked(
                qid, sdir, status_file, binding, source_hash, "validation", issues, source_gaps
            )
        except Exception as exc:  # model/network/session: retryable
            if getattr(exc, "usage_meta", None):
                meta = exc.usage_meta
                write_json(
                    sdir / ("turn-usage-" + meta["call_id"] + ".json"),
                    {"meta": meta, "output": "invalid-json"},
                )
            if getattr(session, "legacy", None):
                return {"qid": qid, "status": "failed", "error": "legacy execution unknown"}
            write_json(
                status_file,
                {
                    "qid": qid,
                    "status": "failed",
                    "executor": "harness" if isinstance(session, ProfileSession) else "fixture",
                    "error": str(exc) if isinstance(exc, SessionError) else type(exc).__name__,
                    "source_hash": source_hash,
                    "updated_at": now_iso(),
                },
            )
            return {
                "qid": qid,
                "status": "failed",
                "error": str(exc) if isinstance(exc, SessionError) else type(exc).__name__,
            }

        doc = {
            "schemaVersion": SCHEMA_VERSION,
            "release": self.release,
            "qid": qid,
            "locales": {loc: result["locales"][loc] for loc in LOCALES},
        }
        try:
            normalized = validate_profile(doc, self.release, qid)
        except ValidationError as exc:
            return self._blocked(
                qid,
                sdir,
                status_file,
                binding,
                source_hash,
                "profile-validation",
                exc.issues,
                source_gaps + result.get("gaps", []),
                result,
            )

        # Translations may not introduce numeric/URL tokens absent from the
        # locked draft facts (no invention through translation).
        locked_tokens = invariant_tokens(result.get("locked_text", ""))
        drift = []
        numeric_variants = []
        for locale in LOCALES:
            block = normalized["locales"][locale]
            blob = "\n".join([block["descriptionMd"]] + [i["valueMd"] for i in block["infobox"]])
            tokens = invariant_tokens(blob)
            for group in ("years", "urls"):
                extra = [t for t in tokens[group] if t not in locked_tokens[group]]
                if extra:
                    drift.append({"locale": locale, "group": group, "values": extra[:8]})
            unexplained_numbers = []
            for t in tokens["numbers"]:
                if t in locked_tokens["numbers"]:
                    continue
                if _numeric_variant_allowed(t, locked_tokens["numbers"]):
                    numeric_variants.append({"locale": locale, "value": t})
                else:
                    unexplained_numbers.append(t)
            if unexplained_numbers:
                drift.append({"locale": locale, "group": "numbers", "values": unexplained_numbers[:8]})
        if drift:
            return self._blocked(
                qid,
                sdir,
                status_file,
                binding,
                source_hash,
                "translation-drift",
                drift,
                source_gaps + result.get("gaps", []),
                result,
            )

        # Evidence integrity: generator already grounded every field against
        # the cleaned source view/raw revision. Here we independently ensure
        # each recorded evidence pointer is bound to a fetched revision.
        quote_issues = []
        revisions = binding.get("revisions", {})
        for key, ev in result["evidence"].get("field_evidence", {}).items():
            lang = ev.get("lang")
            if (
                lang not in revisions
                or ev.get("revision_id") != revisions.get(lang)
                or not str(ev.get("quote", "")).strip()
            ):
                quote_issues.append({"field": key, "code": "evidence-binding-mismatch"})
        for claim in result.get("claims", []):
            ev = claim.get("evidence") or {}
            lang = ev.get("lang")
            if lang not in revisions or ev.get("revision_id") != revisions.get(lang):
                quote_issues.append(
                    {"field": f"claim.{claim.get('id')}", "code": "evidence-binding-mismatch"}
                )
        if quote_issues:
            return self._blocked(
                qid,
                sdir,
                status_file,
                binding,
                source_hash,
                "evidence-recheck",
                quote_issues,
                source_gaps,
                result,
            )

        evidence = {
            "schemaVersion": "school-profile-evidence-v1",
            "release": self.release,
            "qid": qid,
            "names": names,
            "source": binding,
            "gaps": source_gaps + result.get("gaps", []),
            "conflicts": result.get("conflicts", []),
            "numeric_format_variants": numeric_variants,
            "claims": result.get("claims", []),
            "field_evidence": result["evidence"].get("field_evidence", {}),
            "session_id": result.get("session_id"),
            "model": result.get("model"),
            "turns": result.get("turn_meta", {}),
            "reviewed_edits": result.get("edits", []),
            "cache": {"hits": self.sources.hits, "misses": self.sources.misses},
            "generated_at": now_iso(),
            "public_sha256": None,
        }

        # Atomic public switch; evidence first, then public.
        ev_path = self.evidence_path(qid)
        write_json(ev_path, evidence)
        pub.parent.mkdir(parents=True, exist_ok=True)
        public_payload = json_bytes(normalized, sort_keys=False)
        if not pub.is_file() or pub.read_bytes() != public_payload:
            tmp = pub.with_name(pub.name + ".tmp")
            tmp.write_bytes(public_payload)
            os.replace(tmp, pub)
        # Hash the switched file itself, not an in-memory string, so a Windows
        # text-mode newline translation can never make evidence disagree with
        # the bytes returned by sha256_file().
        evidence["public_sha256"] = sha256_file(pub)
        write_json(ev_path, evidence)

        comparison = self.compare_old(qid, normalized)
        if comparison:
            cpath = self.evidence_root / self.release / "comparison" / f"{qid}.md"
            cpath.parent.mkdir(parents=True, exist_ok=True)
            cpath.write_bytes(comparison.encode("utf-8"))

        write_json(
            status_file,
            {
                "qid": qid,
                "status": "exported",
                "source_hash": source_hash,
                "public": str(pub),
                "evidence": str(ev_path),
                "keys": result["expected_keys"],
                "updated_at": now_iso(),
            },
        )
        return {
            "qid": qid,
            "status": "exported",
            "public": str(pub),
            "keys": result["expected_keys"],
            "gaps": evidence["gaps"],
        }

    def _blocked(
        self, qid, sdir, status_file, binding, source_hash, stage, issues, gaps, result=None
    ) -> dict:
        record = {
            "qid": qid,
            "status": "blocked",
            "stage": stage,
            "issues": issues,
            "gaps": gaps,
            "source_hash": source_hash,
            "session_id": (result or {}).get("session_id"),
            "updated_at": now_iso(),
        }
        write_json(sdir / "blocked.json", record)
        write_json(status_file, record)
        # Evidence is still written for audit, but nothing switches public/.
        ev_path = self.evidence_path(qid)
        write_json(
            ev_path,
            {
                "schemaVersion": "school-profile-evidence-v1",
                "release": self.release,
                "qid": qid,
                "source": binding,
                "blocked": {"stage": stage, "issues": issues},
                "gaps": gaps,
                "session_id": (result or {}).get("session_id"),
                "turns": (result or {}).get("turn_meta", {}),
                "generated_at": now_iso(),
            },
        )
        return {"qid": qid, "status": "blocked", "stage": stage, "issues": issues[:5]}

    # -- old profile comparison -------------------------------------------

    def compare_old(self, qid: str, new_doc: dict) -> str | None:
        if not self.old_site_dir:
            return None
        old_root = self.old_site_dir / "universities" / qid
        if not (old_root / "profile.zh.json").is_file() and not (old_root / "profile.en.json").is_file():
            return None

        def cell(text: str, limit: int = 300) -> str:
            return " ".join(str(text or "").split())[:limit].replace("|", "\\|")

        ev_path = self.evidence_path(qid)
        evidence = {}
        if ev_path.is_file():
            try:
                evidence = json.loads(ev_path.read_text(encoding="utf-8"))
            except ValueError:
                evidence = {}
        gaps = evidence.get("gaps", []) if isinstance(evidence, dict) else []
        conflicts = evidence.get("conflicts", []) if isinstance(evidence, dict) else []
        gap_by_field: dict[str, list[str]] = {}
        for g in gaps:
            if isinstance(g, dict) and g.get("field"):
                gap_by_field.setdefault(str(g["field"]), []).append(str(g.get("reason", "gap")))

        lines = [f"# {qid} 旧简介/信息框比对", ""]
        if evidence.get("session_id"):
            lines += [f"- 会话: `{evidence['session_id']}`；模型: {evidence.get('model', '')}", ""]

        for locale in ("zh", "en"):
            old_file = old_root / f"profile.{locale}.json"
            new_block = new_doc.get("locales", {}).get(locale, {})
            new_text = new_block.get("descriptionMd", "")
            if not old_file.is_file():
                lines += [f"## {locale}", "旧站点无该语言文件。", ""]
                continue
            try:
                old_data = json.loads(old_file.read_text(encoding="utf-8"))
            except ValueError:
                lines += [f"## {locale}", "旧文件不可解析。", ""]
                continue
            old_text = _old_description(old_data)
            old_web = str(old_data.get("website", "") or "")
            new_web = next(
                (i.get("valueMd", "") for i in new_block.get("infobox", []) if i.get("key") == "website"),
                "",
            )
            web_state = (
                "一致"
                if old_web.rstrip("/") == new_web.rstrip("/") and old_web
                else (
                    "旧有新无（未通过来源校验）"
                    if old_web and not new_web
                    else ("新增（来自锁定修订）" if new_web else "均无")
                )
            )
            lines += [
                f"## {locale}",
                "| 项 | 旧站点 | 新稿 |",
                "| --- | --- | --- |",
                f"| 简介长度 | {len(old_text)} | {len(new_text)} |",
                f"| 官网 | {cell(old_web, 120) or '(空)'} | "
                f"{cell(new_web, 120) or '(未采)'}（{web_state}） |",
                "",
                "旧简介摘录：",
                "> " + cell(old_text, 400),
                "",
                "新稿仅采用锁定修订中可回查的事实；旧稿中无对应来源引文的概括未直接沿用。",
                "",
            ]

        zh_items = new_doc.get("locales", {}).get("zh", {}).get("infobox", [])
        exported = {i.get("key"): i.get("valueMd", "") for i in zh_items}
        lines += [
            "## 信息框字段处置（以中文稿键序为准）",
            "| key | 字段 | 状态 | 新值或未采原因 |",
            "| --- | --- | --- | --- |",
        ]
        all_keys = list(exported.keys())
        for field, reasons in gap_by_field.items():
            if field not in all_keys and field in LABELS:
                all_keys.append(field)
        for key in all_keys:
            label = LABELS.get(key, {}).get("zh", key) if isinstance(LABELS.get(key), dict) else key
            if key in exported:
                status, detail = "已采", cell(exported[key], 240)
            else:
                reason = "；".join(gap_by_field.get(key, ["未通过证据校验"]))
                if any(isinstance(c, dict) and c.get("field") == key for c in conflicts):
                    reason = "来源冲突，未合并：" + reason
                status, detail = "未采/降级", cell(reason, 240)
            lines.append(f"| {key} | {label} | {status} | {detail} |")

        non_field_gaps = [g for g in gaps if not (isinstance(g, dict) and g.get("field") in LABELS)]
        if non_field_gaps:
            lines += ["", "### 其他缺口"]
            for g in non_field_gaps[:20]:
                lines.append("- " + cell(json.dumps(g, ensure_ascii=False), 240))
        lines += ["", "> 逐字段引文、修订号与用量见同目录上级 evidence JSON。", ""]
        return "\n".join(lines)

    # -- batch + run status -------------------------------------------------

    def run_batch(self, qids: list[str], *, force: bool = False) -> dict:
        results = []
        for qid in qids:
            try:
                results.append(self.run_school(qid, force=force))
            except Exception as exc:  # one school must not stop the batch
                sdir = self.school_dir(qid)
                sdir.mkdir(parents=True, exist_ok=True)
                record = {
                    "qid": qid,
                    "status": "failed",
                    "error": str(exc) if isinstance(exc, SessionError) else type(exc).__name__,
                    "updated_at": now_iso(),
                }
                write_json(sdir / "status.json", record)
                results.append({"qid": qid, "status": "failed", "error": record["error"][:300]})
        counts: dict[str, int] = {}
        for r in results:
            counts[r["status"]] = counts.get(r["status"], 0) + 1
        status = {
            "release": self.release,
            "updated_at": now_iso(),
            "counts": counts,
            "schools": [
                {
                    "qid": r["qid"],
                    "status": r["status"],
                    **({"issues": r.get("issues")} if r.get("issues") else {}),
                    **({"error": r.get("error")} if r.get("error") else {}),
                    **({"skipped": True} if r.get("skipped") else {}),
                }
                for r in results
            ],
        }
        write_json(self.status_path(), status)
        return status


def _old_description(data: dict) -> str:
    if not isinstance(data, dict):
        return ""
    for key in ("description", "descriptionMd", "summary", "intro", "content"):
        value = data.get(key)
        if isinstance(value, str) and value.strip():
            return value
    # Nested locale payload.
    for key in ("profile", "data"):
        nested = data.get(key)
        if isinstance(nested, dict):
            text = _old_description(nested)
            if text:
                return text
    return json.dumps(data, ensure_ascii=False)[:800]
