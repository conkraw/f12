"""Button-driven standalone face-page previews kept in the protected session."""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime
from hashlib import sha256
import json
from threading import Event

from lab_windows import display_clock


PREFIX = "utility_face_page_"
PREVIEW_KEY = PREFIX + "preview"
REVOKE_KEY = PREFIX + "revocation"


def clear_face_page(state) -> None:
    """Revoke captured downloads before discarding preview data and controls."""
    event = state.get(REVOKE_KEY)
    if event is not None:
        event.set()
    for key in tuple(state):
        if isinstance(key, str) and key.startswith(PREFIX):
            state.pop(key, None)


def source_signature(sources: dict) -> str:
    """Fingerprint the complete current room mapping without rendering it."""
    from models import validate_sheet
    from safety_cover_render import COVER_RENDERER_VERSION

    if not isinstance(sources, dict) or len(sources) > 100:
        raise ValueError("The face-page handoff list is invalid or too large.")
    for room, sheet in sources.items():
        if not isinstance(room, str) or not isinstance(sheet, dict) or sheet.get("room") != room:
            raise ValueError("A face-page handoff does not match its room.")
        validate_sheet(sheet)
    payload = json.dumps({"renderer": COVER_RENDERER_VERSION, "sources": sources},
                         sort_keys=True, ensure_ascii=False, separators=(",", ":"),
                         allow_nan=False)
    return sha256(payload.encode("utf-8")).hexdigest()


def preview_matches(preview: dict | None, sources: dict) -> bool:
    """Reject a changed census, changed source, or altered captured snapshot."""
    if not isinstance(preview, dict) or not sources:
        return False
    instant = preview.get("printed_at")
    if (not isinstance(instant, datetime) or instant.tzinfo is None
            or instant.utcoffset() is None or not isinstance(preview.get("html"), str)
            or not preview["html"]):
        return False
    try:
        signature = source_signature(sources)
        return (preview.get("source_signature") == signature
                and source_signature(preview.get("sources")) == signature)
    except (ValueError, TypeError, KeyError, AttributeError):
        return False


def create_face_page(state, sources: dict, *, authorize, printed_at=None) -> bool:
    """Capture one current HTML preview and its clock after explicit generation."""
    if not authorize():
        clear_face_page(state)
        return False
    clear_face_page(state)
    building = Event()
    state[REVOKE_KEY] = building
    try:
        from batching import room_order
        from safety_cover_render import safety_cover_html

        snapshot = deepcopy(sources)
        signature = source_signature(snapshot)
        if not snapshot:
            raise ValueError("Create a handoff before showing the PICU Face Page.")
        snapshot = {room: snapshot[room]
                    for room in sorted(snapshot, key=lambda room: (room_order(room), room))}
        with display_clock(printed_at) as instant:
            html = safety_cover_html(list(snapshot.values()), printed_at=instant)
        if not authorize():
            clear_face_page(state)
            return False
        if building.is_set() or state.get(REVOKE_KEY) is not building:
            return False
        if source_signature(sources) != signature:
            raise ValueError("The handoffs changed. Show the PICU Face Page again.")
        if not isinstance(html, str) or not html:
            raise ValueError("The face-page preview could not be prepared.")
        state[PREVIEW_KEY] = {"sources": snapshot, "source_signature": signature,
                              "printed_at": instant, "html": html}
        return True
    except Exception:
        if state.get(REVOKE_KEY) is building:
            clear_face_page(state)
        raise


def render_face_page_utility(st, *, authorize, get_sources, make_download,
                             embed_html=None) -> None:
    """Render controls without constructing a face page until Show or Refresh."""
    ss = st.session_state
    if not authorize():
        clear_face_page(ss)
        return
    st.subheader("PICU Face Page")
    st.caption("Current handoffs, including your current session edits.")
    try:
        sources = get_sources()
    except ValueError as exc:
        clear_face_page(ss)
        st.error(str(exc))
        return
    except Exception:
        clear_face_page(ss)
        st.error("The current handoffs could not be loaded. Show the face page again.")
        return
    if not sources:
        clear_face_page(ss)
        st.info("Create a handoff first, then show the PICU Face Page here.")
        return
    preview = ss.get(PREVIEW_KEY)
    event = ss.get(REVOKE_KEY)
    if preview is not None and (event is None or event.is_set()
                                or not preview_matches(preview, sources)):
        clear_face_page(ss)
        preview = None
    label = "Refresh PICU Face Page" if preview is not None else "Show PICU Face Page"
    if st.button(label, key=PREFIX + "show", type="primary"):
        try:
            created = create_face_page(ss, sources, authorize=authorize)
        except Exception:
            clear_face_page(ss)
            st.error("The face-page preview could not be prepared. Show it again.")
        else:
            if created:
                st.rerun()
                return
        preview = ss.get(PREVIEW_KEY)
    if preview is None:
        return
    if st.button("Hide face page", key=PREFIX + "hide"):
        clear_face_page(ss)
        st.rerun()
        return
    if not authorize():
        clear_face_page(ss)
        return
    try:
        download = make_download(preview)
        if not callable(download):
            raise ValueError("A lazy face-page download is required.")
        if not authorize():
            clear_face_page(ss)
            return
        if embed_html is None:
            from streamlit.components.v1 import html as embed_html
        # Keep the existing table readable in a narrow Utilities column.
        # This wrapper affects only the preview, never the shared renderer.
        html = ('<div style="width:100%;overflow-x:auto">'
                '<div style="min-width:1008px">' + preview["html"] + '</div></div>')
        embed_html(html, height=650, scrolling=True)
        st.download_button("Download face page (PDF)", download,
                           file_name="picu_face_page.pdf", mime="application/pdf",
                           key=PREFIX + "download", on_click="ignore")
    except Exception:
        clear_face_page(ss)
        st.error("The face page could not be displayed. Show it again.")
