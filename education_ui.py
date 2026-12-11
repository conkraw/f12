"""Protected editing of encrypted teaching pages and their literal triggers."""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from admin_access import EDUCATION_PREFIX as PREFIX
from education_rules import matching_topic_ids
from education_store import (
    cooldown_until, create_topic, set_service, update_topic, upsert_topic,
    validate_topic_fields,
)


_NEW = "__new__"
_EASTERN = ZoneInfo("America/New_York")


def _notice(state, text, kind="success"):
    state[PREFIX + "notice"] = (kind, text)


def _cache(state, library, sha):
    state[PREFIX + "library"] = deepcopy(library)
    state[PREFIX + "sha"] = sha
    state[PREFIX + "service"] = library["on_service"]


def _reset_editor(state):
    state.pop(PREFIX + "editor_revision", None)
    generation = state.get(PREFIX + "upload_generation", 0)
    state.pop(PREFIX + "upload_" + str(generation), None)
    state[PREFIX + "upload_generation"] = generation + 1


def _lines(value):
    if not isinstance(value, str):
        raise ValueError("Enter one trigger per line.")
    values = []
    seen = set()
    for raw in value.splitlines():
        item = raw.strip()
        if item and item.casefold() not in seen:
            values.append(item)
            seen.add(item.casefold())
    return values


def editor_rules(state):
    """Build declarative rules only. User-entered text is never a regex."""
    match = state.get(PREFIX + "edit_match", "contains")
    rules = []
    for name, kind in (("diagnoses", "diagnosis"), ("medications", "medication"),
                       ("modes", "ventilator_mode")):
        for value in _lines(state.get(PREFIX + "edit_" + name, "")):
            rules.append({"kind": kind, "value": value,
                          "match": "exact" if kind == "ventilator_mode" else match})
    monitoring = state.get(PREFIX + "edit_monitoring", [])
    if not isinstance(monitoring, list) or any(value != "icp_cpp" for value in monitoring):
        raise ValueError("Choose ICP / CPP monitoring.")
    for value in dict.fromkeys(monitoring):
        rules.append({"kind": "monitoring", "value": value, "match": "exact"})
    if not rules:
        raise ValueError("Add at least one diagnosis, medication, respiratory mode or monitoring trigger.")
    return rules


def _stamp(value):
    if not value:
        return "Never"
    when = value if isinstance(value, datetime) else datetime.fromisoformat(value.replace("Z", "+00:00"))
    return when.astimezone(_EASTERN).strftime("%m/%d/%Y %I:%M %p %Z")


def reload_education(state, store, authorize):
    if not authorize():
        return
    try:
        library, sha = store.load()
        if not authorize():
            return
        _cache(state, library, sha)
        _reset_editor(state)
        state[PREFIX + "service_labels"] = "\n".join(library["excluded_services"])
        state.pop(PREFIX + "load_error", None)
    except Exception:
        state[PREFIX + "load_error"] = "Education could not be loaded. Reload to try again."


def save_service(state, store, authorize):
    if not authorize():
        return
    desired = bool(state.get(PREFIX + "service"))
    try:
        library, sha = store.load()
        candidate = set_service(library, desired)
        if not authorize():
            return
        saved_sha = store.save(candidate, sha)
        _cache(state, candidate, saved_sha)
        _notice(state, "Education printing is on." if desired else "Education printing is off.")
    except Exception:
        cached = state.get(PREFIX + "library", {})
        state[PREFIX + "service"] = bool(cached.get("on_service"))
        _notice(state, "The printing setting was not confirmed. Reload Education before trying again.", "error")


def save_exclusions(state, store, authorize):
    if not authorize():
        return
    try:
        labels = _lines(state.get(PREFIX + "service_labels", ""))
        if not labels:
            raise ValueError("Keep at least one pediatric cardiothoracic surgery service label.")
        library, sha = store.load()
        candidate = deepcopy(library)
        candidate["excluded_services"] = labels
        if not authorize():
            return
        saved_sha = store.save(candidate, sha)
        _cache(state, candidate, saved_sha)
        _notice(state, "Cardiothoracic surgery service labels saved.")
    except ValueError as exc:
        _notice(state, str(exc), "error")
    except Exception:
        _notice(state, "The service labels were not confirmed. Reload Education before trying again.", "error")


def save_topic(state, store, authorize):
    if not authorize():
        return
    try:
        title = str(state.get(PREFIX + "edit_title", "")).strip()
        if not title:
            raise ValueError("Enter a title for the one-pager.")
        rules = editor_rules(state)
        validate_topic_fields(title, rules,
                              enabled=bool(state.get(PREFIX + "edit_enabled", True)),
                              match_mode=state.get(PREFIX + "edit_match_mode", "any"))
        selected = state.get(PREFIX + "selected", _NEW)
        old_library = state.get(PREFIX + "library", {})
        old_topic = next((t for t in old_library.get("topics", []) if t["id"] == selected), None)
        upload_key = PREFIX + "upload_" + str(state.get(PREFIX + "upload_generation", 0))
        upload = state.get(upload_key)
        if old_topic is None and upload is None:
            raise ValueError("Upload a single-page PDF for the new one-pager.")
        descriptor = old_topic["pdf"] if old_topic else None
        if upload is not None:
            raw = upload.getvalue()
            # Validate and upload only after the explicit form submission.
            if not authorize():
                return
            descriptor = store.upload_pdf(raw)
        library, sha = store.load()
        if old_topic is None:
            topic = create_topic(title, rules, descriptor,
                                 enabled=bool(state.get(PREFIX + "edit_enabled", True)),
                                 match_mode=state.get(PREFIX + "edit_match_mode", "any"))
        else:
            current = next((t for t in library["topics"] if t["id"] == selected), None)
            if current is None or current["revision"] != old_topic["revision"]:
                raise ValueError("This one-pager changed in another session. Reload Education before saving it.")
            topic = update_topic(current, title=title, rules=rules, pdf=descriptor,
                                 enabled=bool(state.get(PREFIX + "edit_enabled", True)),
                                 match_mode=state.get(PREFIX + "edit_match_mode", "any"))
        candidate = upsert_topic(library, topic)
        if not authorize():
            return
        saved_sha = store.save(candidate, sha)
        _cache(state, candidate, saved_sha)
        state[PREFIX + "selected"] = topic["id"]
        _reset_editor(state)
        _notice(state, "One-pager and triggers saved.")
    except ValueError as exc:
        _notice(state, str(exc), "error")
    except Exception:
        _notice(state, "The one-pager save was not confirmed. Your form is kept. Reload Education before trying again.", "error")


def _seed_editor(state, topic):
    state.pop(PREFIX + "edit_overdose", None)
    revision = ("6.153", topic["id"], topic["revision"]) if topic else ("6.153", _NEW, "")
    if state.get(PREFIX + "editor_revision") == revision:
        return
    rules = topic["rules"] if topic else []
    state[PREFIX + "edit_title"] = topic["title"] if topic else ""
    state[PREFIX + "edit_enabled"] = topic["enabled"] if topic else True
    state[PREFIX + "edit_match_mode"] = topic["match_mode"] if topic else "any"
    word_rules = [r for r in rules if r["kind"] in ("diagnosis", "medication")]
    state[PREFIX + "edit_match"] = word_rules[0]["match"] if word_rules else "contains"
    state[PREFIX + "edit_monitoring"] = [r["value"] for r in rules if r["kind"] == "monitoring"]
    for name, kind in (("diagnoses", "diagnosis"), ("medications", "medication"),
                       ("modes", "ventilator_mode")):
        state[PREFIX + "edit_" + name] = "\n".join(r["value"] for r in rules if r["kind"] == kind)
    state[PREFIX + "editor_revision"] = revision


def render_education(st, store, *, authorize, get_sources, clinical_settings=None,
                     make_download=None):
    if not authorize():
        return
    if store is None:
        st.info("Connect the app's shared GitHub storage to save encrypted education one-pagers.")
        return
    ss = st.session_state
    if PREFIX + "library" not in ss:
        reload_education(ss, store, authorize)
    if not authorize():
        return
    st.caption("One matching teaching page prints after the PICU Face Page. Each one-pager has a 14-day interval between uses.")
    st.button("Reload Education", key=PREFIX + "reload", on_click=reload_education,
              args=(ss, store, authorize))
    if ss.get(PREFIX + "load_error"):
        st.error(ss[PREFIX + "load_error"])
    library = ss.get(PREFIX + "library")
    if library is None:
        return
    if PREFIX + "notice" in ss:
        kind, text = ss.pop(PREFIX + "notice")
        getattr(st, kind)(text)
    st.checkbox("Include education while I am on service", key=PREFIX + "service",
                on_change=save_service, args=(ss, store, authorize))
    st.caption("The setting is shared. When several pages qualify, a never-used page is chosen first, then the page used longest ago.")
    topics = library["topics"]
    try:
        matches = set(matching_topic_ids(topics, list(get_sources().values()),
                                        settings=clinical_settings,
                                        excluded_services=library["excluded_services"]))
    except Exception:
        matches = set()
    if topics:
        now = datetime.now(timezone.utc)
        rows = []
        for topic in topics:
            history = library["history"].get(topic["id"], {})
            until = cooldown_until(library, topic["id"])
            rows.append({"One-pager": topic["title"], "Enabled": topic["enabled"],
                         "Matches current list": topic["id"] in matches,
                         "Last included": _stamp(history.get("printed_at")),
                         "Available": _stamp(until) if until and until > now else "Now"})
        st.dataframe(rows, hide_index=True, use_container_width=True)
    options = [_NEW] + [t["id"] for t in topics]
    names = {t["id"]: t["title"] for t in topics}
    if ss.get(PREFIX + "selected") not in options:
        ss[PREFIX + "selected"] = _NEW
    selected = st.selectbox("One-pager", options, key=PREFIX + "selected",
                            format_func=lambda value: "Add a new one-pager" if value == _NEW else names[value],
                            on_change=_reset_editor, args=(ss,))
    topic = next((t for t in topics if t["id"] == selected), None)
    _seed_editor(ss, topic)
    with st.form(PREFIX + "editor"):
        st.text_input("Title", key=PREFIX + "edit_title", max_chars=160)
        st.checkbox("Enabled", key=PREFIX + "edit_enabled")
        st.file_uploader("Single-page PDF" if topic is None else "Replace PDF (optional)", type=["pdf"],
                         key=PREFIX + "upload_" + str(ss.get(PREFIX + "upload_generation", 0)),
                         help="Upload one unencrypted PDF page, up to 5 MB.")
        st.selectbox("Trigger rule", ["any", "all"], key=PREFIX + "edit_match_mode",
                     format_func=lambda value: "Match any trigger" if value == "any" else "Match every trigger in one patient")
        st.text_area("Diagnosis terms, one per line", key=PREFIX + "edit_diagnoses", height=85,
                     help="Use the diagnosis wording or abbreviations in your handoff.")
        if topic and any(rule["kind"] == "diagnosis_group" for rule in topic["rules"]):
            st.caption("This sheet has a previously saved overdose shortcut. Enter your diagnosis terms and save to replace that shortcut with the triggers shown here.")
        st.text_area("Medication names, one per line", key=PREFIX + "edit_medications", height=85,
                     help="For example: dobutamine")
        st.text_area("Respiratory modes, one per line", key=PREFIX + "edit_modes", height=85,
                     help="For example: PRVC, PC, NAVA, CPAP, BIPAP or HFNC, each on its own line.")
        st.multiselect("Monitoring triggers", ["icp_cpp"], key=PREFIX + "edit_monitoring",
                        format_func=lambda value: "ICP / CPP monitoring",
                        help="Matches included ICP or CPP readings, or an active ICP monitor or EVD in the handoff.")
        st.selectbox("Diagnosis and medication matching", ["contains", "exact"], key=PREFIX + "edit_match",
                     format_func=lambda value: "Contains these words" if value == "contains" else "Exact name")
        st.form_submit_button("Save one-pager", type="primary", on_click=save_topic,
                              args=(ss, store, authorize))
    if topic is not None and make_download is not None and authorize():
        st.download_button("Download this one-pager", make_download(topic["pdf"]),
                           file_name="education_one_pager.pdf", mime="application/pdf",
                           key=PREFIX + "download", on_click="ignore")
        st.caption("Opening this reference does not start its handoff-printing interval. Updating a page or its triggers keeps its existing interval.")
    with st.expander("Cardiothoracic surgery service labels", expanded=False):
        st.caption("These exact Hospital Service labels are excluded from triggering education. Other cardiac diagnoses and services remain eligible.")
        if PREFIX + "service_labels" not in ss:
            ss[PREFIX + "service_labels"] = "\n".join(library["excluded_services"])
        with st.form(PREFIX + "services"):
            st.text_area("Pediatric cardiothoracic surgery service names, one per line",
                         key=PREFIX + "service_labels", height=100)
            st.form_submit_button("Save service labels", on_click=save_exclusions,
                                  args=(ss, store, authorize))
    st.caption("The PDFs, titles, triggers and use dates are encrypted before they are saved to GitHub.")
