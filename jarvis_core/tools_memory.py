"""Memory tools (Jarvis 2.0 7.3): save a note, search notes and the user's indexed folders, forget a note.

Folders are added and the embedding model is chosen only from the command line (iris-settings memory ...); no tool
can do either. See jarvis_core/memory.py for the rules.
"""
from . import app_notes, memory
from .tooling import Assessment, ToolDef


def memory_save(text):
    return memory.save_note(text, source="assistant")


def memory_search(query, limit=5):
    results = memory.search(query, limit)
    if not results:
        return {"ok": True, "results": [], "note": "Nothing in your notes or indexed folders matches that."}
    return {"ok": True, "results": results}


def memory_forget(note_id):
    return memory.forget_note(note_id)


def _forget_risk(args):
    found = memory.note(args.get("note_id", 0))
    shown = f"\"{found['text'][:300]}\" (saved {found['created'][:10]})" if found else "a note that doesn't exist"
    return Assessment("consequential", f"Forget note {args.get('note_id')}: {shown}")


def _notes(call):
    try:
        return call()
    except app_notes.AppNotesError as error:
        return {"ok": False, "error": str(error)}


def app_notes_list(app=""):
    return _notes(lambda: app_notes.listing(app))


def app_notes_add(app, text):
    return _notes(lambda: app_notes.add(app, text))


def app_notes_delete(note_id):
    return _notes(lambda: app_notes.delete(note_id))


def app_notes_wipe():
    return app_notes.wipe()


APP_NOTE_TOOLS = [
    ToolDef("app_notes_list", "List the notes the user asked you to keep about an application (process name such as "
            "chrome.exe; empty = all apps).", app_notes_list, {"app": {"type": "string", "maxLength": 60}}, (), "read",
            ("memory",)),
    ToolDef("app_notes_add", "Save a short note about one application, only when the user asks you to remember "
            "something about that app. Never notes from the screen, never passwords or keys.", app_notes_add,
            {"app": {"type": "string", "maxLength": 60}, "text": {"type": "string", "maxLength": app_notes.NOTE_MAX}},
            ("app", "text"), "routine", ("memory",)),
    ToolDef("app_notes_delete", "Delete one application note by its id (from app_notes_list).", app_notes_delete,
            {"note_id": {"type": "integer", "minimum": 1}}, ("note_id",), "routine", ("memory",)),
    ToolDef("app_notes_wipe", "Delete every application note.", app_notes_wipe, risk="consequential",
            groups=("memory",)),
]

TOOLS = [
    ToolDef("memory_save", "Save a note to the user's local memory, only when the user asks you to remember "
            "something (a fact, a decision, where something is). Never save passwords or keys.", memory_save,
            {"text": {"type": "string", "maxLength": memory.NOTE_MAX}}, ("text",), "routine", ("memory",)),
    ToolDef("memory_search", "Search the user's saved notes and the folders they chose to index (documents, notes, "
            "code), by keywords and meaning. Use for 'what did I note about…', 'find in my documents…'.",
            memory_search, {"query": {"type": "string", "maxLength": 300},
                            "limit": {"type": "integer", "minimum": 1, "maximum": 10}}, ("query",), "read",
            ("memory",)),
    ToolDef("memory_forget", "Delete one saved note by its id (from memory_search results).", memory_forget,
            {"note_id": {"type": "integer", "minimum": 1}}, ("note_id",), _forget_risk, ("memory",)),
]
