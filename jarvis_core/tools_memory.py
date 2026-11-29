"""Memory tools (Jarvis 2.0 7.3): save a note, search notes and the user's indexed folders, forget a note.

Folders are added and the embedding model is chosen only from the command line (jarvis-settings memory ...); no tool
can do either. See jarvis_core/memory.py for the rules.
"""
from . import memory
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
