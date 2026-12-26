"""Trusted Jarvis settings: permission mode, approved folders, grants, profile.

Only you run this (or use the dashboard Security tab). No model tool can call it.
"""
import argparse
import json
import os
from pathlib import Path

from jarvis_core import state
from jarvis_core.branding import ASSISTANT_NAME


RESTART_HINT = (f"Restart {ASSISTANT_NAME} so it uses this: in PowerShell run "
                "'Get-ScheduledTask Iris-VoiceCallServer,OpenJarvis-VoiceCallServer -ErrorAction SilentlyContinue | "
                "ForEach-Object { Stop-ScheduledTask $_.TaskName; Start-ScheduledTask $_.TaskName }' "
                "(the second name is the one used before the rename).")


def maintenance_command(args):
    """Backups, restore, update and rollback (v2 8.6). Each change asks for a typed yes."""
    from jarvis_core import maintenance

    if args.action == "backup":
        path = maintenance.backup(with_recordings=args.with_recordings)
        print(f"Backed up to {path}\nIt holds personal data and the phone push key: keep it private. "
              "API keys are not in it.")
        return 0
    if args.action == "backups":
        for name in maintenance.backups():
            print(" ", name)
        return 0
    if args.action == "restore":
        manifest = maintenance.inspect(args.zip)
        print(f"Backup from {manifest['created']} ({ASSISTANT_NAME} {manifest.get('jarvis')}), {len(manifest['files'])} files:")
        print("  " + ", ".join(sorted(manifest["files"]))[:900])
        print("Restoring replaces those files. Your current data is backed up first.")
        answer = input("Restore it? Type yes to restore: ").strip().casefold()
        try:
            safety = maintenance.restore(args.zip, answer == "yes")
        except PermissionError:
            print("Nothing restored.")
            return 1
        print(f"Restored. The data from before is in {safety}.\n{RESTART_HINT}")
        return 0
    if args.action == "update":
        plan = maintenance.pending_update()
        if not plan["commits"]:
            print(f"{ASSISTANT_NAME} is up to date.")
            return 0
        print(f"{len(plan['commits'])} new change(s):")
        for line in plan["commits"][:30]:
            print("  " + line)
        answer = input("Update now? (your data is backed up first) Type yes to update: ").strip().casefold()
        try:
            result = maintenance.update(answer == "yes")
        except PermissionError:
            print("Not updated.")
            return 1
        print(json.dumps(result, indent=2))
        if result.get("updated"):
            print(RESTART_HINT)
        return 0 if result.get("updated") else 1
    entries = [e for e in maintenance.history() if e.get("verified") and not e.get("undone")]
    if not entries:
        print("There's no update to roll back.")
        return 1
    last = entries[-1]
    print(f"Roll back the update of {last['time']} ({last['to'][:9]} -> {last['from'][:9]}) and restore the data "
          f"backed up just before it ({last['backup']})? Changes since then are kept in a safety backup.")
    answer = input("Type yes to roll back: ").strip().casefold()
    try:
        print(json.dumps(maintenance.rollback(answer == "yes"), indent=2))
    except PermissionError:
        print("Not rolled back.")
        return 1
    print(RESTART_HINT)
    return 0


def migrate_command(args):
    """The data migrations behind the rebrand (jarvis_core/migrations.py): status, run now, list backups, restore one
    (asks first; holds the rolled-back migrations) and release a held one. Nothing here deletes data."""
    from jarvis_core import migrations

    if args.migrate_action == "status":
        print(json.dumps(migrations.status(), indent=2))
        return 0
    if args.migrate_action == "run":
        result = migrations.run()
        print(json.dumps(result, indent=2))
        return 0 if result["status"] in ("nothing-to-do", "applied") else 1
    if args.migrate_action == "restore":
        if not args.target:
            print("Name a backup folder (see `migrate status`).")
            return 1
        try:
            manifest = migrations.inspect(migrations.backups_folder() / args.target
                                          if not Path(args.target).is_absolute() else args.target)
        except (OSError, ValueError) as error:
            print(f"Can't use that backup: {error}")
            return 1
        print(f"Backup from {manifest['created']} for {', '.join(manifest['migrations'])}: {len(manifest['files'])} file(s).")
        print("Restoring puts those files back and holds those migrations until `migrate release <id>`. "
              "The current state of the same files is backed up first. Nothing is deleted.")
        answer = input("Type yes to restore: ").strip().casefold()
        try:
            safety = migrations.restore(args.target, answer == "yes")
        except PermissionError:
            print("Nothing restored.")
            return 1
        print(f"Restored. The state from before is in {safety}. {RESTART_HINT}")
        return 0
    if args.migrate_action == "release":
        print("Released: it runs at the next start." if migrations.release(args.target) else "That migration is not held.")
        return 0
    return 1


def vpn_command(args, parser):
    """The private-VPN connection (jarvis_core/connect_vpn.py): off by default; status prints the effective
    configuration (no secrets: the certificate key file is only checked to exist)."""
    from jarvis_core import connect_vpn

    if args.vpn_action == "set":
        change = {}
        if args.bind is not None:
            if not connect_vpn.private_ipv4(args.bind):
                parser.error("--bind must be this PC's private VPN address (for example 10.77.0.2), never 0.0.0.0")
            change["connect_vpn_bind"] = connect_vpn.private_ipv4(args.bind)
        if args.port is not None:
            if not 1 <= args.port <= 65535 or args.port == connect_vpn.MAIN_PORT:
                parser.error(f"--port must be 1-65535 and not {ASSISTANT_NAME}'s own port")
            change["connect_vpn_port"] = args.port
        if args.domain is not None:
            if not connect_vpn.clean_domain(args.domain):
                parser.error("--domain must be a DNS name such as host.duckdns.org")
            change["connect_vpn_domain"] = connect_vpn.clean_domain(args.domain)
        if args.cert_dir is not None:
            folder = Path(args.cert_dir).expanduser()
            if not folder.is_absolute():
                parser.error("--cert-dir must be a full path")
            change["connect_vpn_cert_dir"] = str(folder)
        if args.peer:
            peers = [connect_vpn.private_ipv4(item) for item in args.peer]
            if not all(peers):
                parser.error("--peer must be a private address of the phone on the VPN (for example 10.77.0.3)")
            change["connect_vpn_peers"] = list(dict.fromkeys(peers))
        if args.live_address is not None:
            if args.live_address and not (ipaddress_private(args.live_address)):
                parser.error("--live-address must be this PC's private VPN address, or '' to clear it")
            change["live_address"] = args.live_address
        if change:
            state.save_settings(change)
    elif args.vpn_action in ("on", "off"):
        if args.vpn_action == "on":
            config = connect_vpn.settings()
            problem = config["problems"][0] if config["problems"] else connect_vpn.check_cert(config)[0]
            if problem:
                print(f"Not turned on: {problem}")
                print(json.dumps(vpn_summary(), indent=2))
                return 1
        state.save_settings({"connect_vpn_enabled": args.vpn_action == "on"})
    print(json.dumps(vpn_summary(), indent=2))
    print(f"The VPN listener follows this within about 15 seconds while {ASSISTANT_NAME} is running (no restart). "
          f"A changed --live-address ({ASSISTANT_NAME} Live / LiveKit) needs a {ASSISTANT_NAME} restart. "
          "Tailscale and the home network are not affected.")
    return 0


def ipaddress_private(value):
    from jarvis_core import connect_vpn

    return bool(connect_vpn.private_ipv4(value))


def vpn_summary():
    from jarvis_core import connect_vpn, livekit_server

    info = connect_vpn.status()
    info.pop("running", None)  # that is the running server's state; this process only reads the settings
    info["live_address"] = livekit_server.live_address()
    return info


def memory_command(args):
    """Local memory (v2 7.3). Only this command line adds folders or picks the embedding model."""
    from jarvis_core import memory

    action, value = args.memory_action, args.value
    if action == "status":
        print(json.dumps(memory.status(), indent=2))
        for folder in memory.folders():
            print(f"  folder: {folder['path']}  ({folder['files']} files)")
    elif action == "list":
        for item in memory.notes():
            print(f"  [{item['id']}] {item['created'][:10]}  {item['text']}")
    elif action == "search":
        for item in memory.search(value, 10):
            print(f"  {item['kind']} {item['id']}  {item['where']}\n    {item['text'][:300]}")
    elif action == "forget":
        print(memory.forget_note(int(value)))
    elif action == "forget-all":
        print("This deletes every saved note and the whole document index (your files themselves are untouched).")
        if input("Type yes to delete: ").strip().casefold() != "yes":
            print("Nothing deleted.")
            return 1
        print(memory.forget_all())
    elif action == "add-folder":
        folder = memory.add_folder(value)
        print(f"Indexing {folder} ...")
        print(memory.reindex())
    elif action == "remove-folder":
        print("Removed from the index:", memory.remove_folder(value))
    elif action == "reindex":
        print(memory.reindex())
    elif action == "embed-model":
        model = memory.set_embed_model(value)
        print(f"Embedding model: {model or 'off (keyword search only)'}")
        if model:
            print(memory.reindex())
    return 0


def _show_tools(mcp_client, listing):
    for entry in mcp_client.describe(listing):
        mark = "" if entry["usable"] else f"  (can't be used: {entry['reason']})"
        print(f"  {entry['name']}: {entry['description'] or '(no description)'}{mark}")
        if entry.get("arguments"):
            print(f"      arguments: {entry['arguments']}")


def mcp_command(args):
    """MCP servers (v2 7.2): nothing runs or is approved without the user's typed yes."""
    from jarvis_core import mcp_client

    if args.mcp_action == "list":
        data = mcp_client.registry()
        if not data:
            print("No MCP servers added.")
        for server, record in sorted(data.items()):
            print(f"{server}: {' '.join(record['command'])}  (approved {record['approved'][:10]})")
            for name, info in sorted(record["tools"].items()):
                try:
                    mcp_client.convert_schema(info.get("inputSchema"))
                    note = ""
                except ValueError as error:
                    note = f"  (not used: {error})"
                print(f"  {mcp_client.tool_name(server, name):40} {info['risk']}{note}")
        return 0
    if args.mcp_action == "remove":
        mcp_client.remove(args.server)
        print(f"Removed {args.server}.")
        return 0
    if args.mcp_action == "risk":
        if len(args.rest) != 2:
            print("usage: iris-settings mcp risk <server> <tool> <read|routine|consequential|advanced>")
            return 2
        mcp_client.set_risk(args.server, args.rest[0], args.rest[1])
        print(f"{args.server} {args.rest[0]} is now {args.rest[1]}.")
        return 0
    if args.mcp_action == "add":
        command = mcp_client.resolve(args.rest)
        secrets = dict(item.split("=", 1) for item in args.secret if "=" in item)
    else:  # refresh
        record = mcp_client.registry().get(args.server)
        if not record:
            print(f"'{args.server}' isn't an added MCP server.")
            return 1
        command, secrets = record["command"], record.get("secrets", {})
    print(f"{ASSISTANT_NAME} will start this program to see what tools it offers:")
    print("  " + " ".join(command))
    if secrets:
        print(f"  with these keys from Credential Manager: {', '.join(f'{k}={v}' for k, v in secrets.items())}")
    if input("Start it? Type yes to continue: ").strip().casefold() != "yes":
        print("Nothing started.")
        return 1
    listing = mcp_client.probe(args.server, command, secrets)
    if args.mcp_action == "refresh":
        diff = mcp_client.changes(args.server, listing)
        print("Changes since you approved it:", json.dumps(diff))
    print(f"{args.server} offers {len(listing)} tools:")
    _show_tools(mcp_client, listing)
    print("Every tool will ask you before it runs (consequential) until you lower it with "
          "'iris-settings mcp risk'. Its output is treated as untrusted.")
    answer = input("Approve these tools? Type yes to approve: ").strip().casefold()
    try:
        mcp_client.approve(args.server, command, secrets, listing, answer == "yes")
    except PermissionError:
        print("Not approved; nothing changed.")
        return 1
    print("Approved.")
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser("show")
    commands.add_parser("mode").add_argument("mode", choices=state.MODES)
    commands.add_parser("add-root").add_argument("folder")
    commands.add_parser("remove-root").add_argument("folder")
    commands.add_parser("grant").add_argument("grant", choices=state.GRANTABLE)
    commands.add_parser("revoke").add_argument("grant", choices=state.GRANTABLE)
    commands.add_parser("profile").add_argument("profile", choices=("eco", "balanced", "performance"))
    local_cmd = commands.add_parser("local-brain", help="The local brain: ollama (default) or llamacpp (a llama.cpp "
                                    "server you run on this PC, e.g. llama-server --jinja -m model.gguf --port 8080)")
    local_cmd.add_argument("provider", choices=("ollama", "llamacpp"))
    local_cmd.add_argument("--url", default="", help="the llama.cpp server on this PC, e.g. http://127.0.0.1:8080")
    local_cmd.add_argument("--model", default="", help="the model id the server reports (see its /v1/models)")
    deep_cmd = commands.add_parser("deep-brain", help="Configure or manage the optional Colibri server")
    deep_cmd.add_argument("deep_action", choices=("off", "colibri", "start", "stop", "status"))
    deep_cmd.add_argument("--model-dir", help="the folder containing the Colibri model")
    deep_cmd.add_argument("--model-id", help="the model ID to serve, defaults to the model folder's name")
    deep_cmd.add_argument("--engine-dir", help="the folder containing the coli launcher")
    deep_cmd.add_argument("--vram", type=int, default=5, metavar="GB",
                          help="the GPU memory budget in GB")
    commands.add_parser("hardware", help="Show this PC's RAM, CPU and GPU and the setup that suits it (changes nothing)")
    commands.add_parser("diagnostics", help="Write a diagnostics zip (no secrets, conversations or recordings)")
    skills_cmd = commands.add_parser("skills", help="List, install (asks first) or uninstall skills")
    skills_cmd.add_argument("skill_action", choices=("list", "install", "uninstall"))
    skills_cmd.add_argument("target", nargs="?", default="", help="a skill folder or SKILL.md to install, or a name")
    backup_cmd = commands.add_parser("backup", help=f"Back up your {ASSISTANT_NAME} data (no API keys) to a zip")
    backup_cmd.add_argument("--with-recordings", action="store_true", help="include the wake-word recordings")
    commands.add_parser("backups", help="List backups")
    commands.add_parser("restore", help="Restore a backup (asks first; backs up the current data before)"
                        ).add_argument("zip")
    commands.add_parser("update", help=f"Update {ASSISTANT_NAME} from GitHub (asks first; backs up; rolls back if checks fail)")
    commands.add_parser("rollback", help="Go back to the version (and data) from before the last update")
    migrate_cmd = commands.add_parser("migrate", help="Data migrations of the rebrand: status, run, restore a backup, release")
    migrate_cmd.add_argument("migrate_action", choices=("status", "run", "restore", "release"))
    migrate_cmd.add_argument("target", nargs="?", default="", help="a backup folder name (restore) or a migration id (release)")
    memory_cmd = commands.add_parser("memory", help="Local notes and document search: status, list, search, "
                                     "forget, forget-all, add-folder, remove-folder, reindex, embed-model")
    memory_cmd.add_argument("memory_action", choices=("status", "list", "search", "forget", "forget-all",
                                                      "add-folder", "remove-folder", "reindex", "embed-model"))
    memory_cmd.add_argument("value", nargs="?", default="", help="words to search, a note id, a folder or a model")
    mcp_cmd = commands.add_parser("mcp", help="Add (asks first), list, refresh, set risk for, or remove MCP servers")
    mcp_cmd.add_argument("mcp_action", choices=("list", "add", "refresh", "risk", "remove"))
    mcp_cmd.add_argument("server", nargs="?", default="")
    mcp_cmd.add_argument("rest", nargs="*", help="add: the command and its arguments; risk: <tool> <risk>")
    mcp_cmd.add_argument("--secret", action="append", default=[],
                         help="ENV_VAR=secret-name: give the server a key stored in Windows Credential Manager")
    vpn_cmd = commands.add_parser("vpn", help="The private VPN connection (off by default): status, on, off, or set "
                                  "--bind --port --domain --cert-dir --peer --live-address")
    vpn_cmd.add_argument("vpn_action", choices=("status", "on", "off", "set"))
    vpn_cmd.add_argument("--bind", help="this PC's VPN address to listen on (default 10.77.0.2)")
    vpn_cmd.add_argument("--port", type=int, help="the HTTPS port (default 443)")
    vpn_cmd.add_argument("--domain", help="the VPN name on the certificate (host.duckdns.org)")
    vpn_cmd.add_argument("--cert-dir", help="the folder with <domain>.crt and <domain>.key")
    vpn_cmd.add_argument("--peer", action="append", help="a phone's VPN address that may connect (repeat; "
                         "default 10.77.0.3)")
    vpn_cmd.add_argument("--live-address", help=f"also run {ASSISTANT_NAME} Live (LiveKit) on this VPN address; '' clears it")
    commands.add_parser("audit").add_argument("--limit", type=int, default=30)
    commands.add_parser("cloud").add_argument("switch", choices=("on", "off"))
    local_only = commands.add_parser("local-only", help="Strict local-only mode: nothing goes to a cloud AI or speech "
                                     "service (show, on, off). Turning it off asks you to type yes.")
    local_only.add_argument("switch", nargs="?", choices=("show", "on", "off"), default="show")
    commands.add_parser("codex-hook", help=f"Approve Codex prompts from your phone: on adds {ASSISTANT_NAME}'s hook to "
                        "~/.codex/hooks.json (Codex then asks you to trust it in /hooks)").add_argument(
        "switch", choices=("on", "off"))
    commands.add_parser("cloud-model").add_argument("model", choices=("openai/gpt-oss-120b", "openai/gpt-oss-20b"))
    commands.add_parser("cloud-key", help="Store your Groq API key in Windows Credential Manager (typed hidden).")
    commands.add_parser("cloud-key-remove")
    commands.add_parser("cloud-provider").add_argument("provider", choices=("groq", "claude"))
    commands.add_parser("claude-model", help="Model behind the Claude endpoint: haiku, sonnet, or gpt-sol "
                        "(GPT Sol 6.2, only through a proxy)").add_argument("model", choices=("haiku", "sonnet", "opus", "gpt-sol"))
    commands.add_parser("cloud-scope", help="safe: only non-personal requests go to the cloud brain (privacy guard). "
                        "all: the cloud brain handles everything, including files, screen and desktop."
                        ).add_argument("scope", choices=("safe", "all"))
    commands.add_parser("claude-key", help="Store your Claude API key in Windows Credential Manager (typed hidden).")
    commands.add_parser("claude-key-remove")
    commands.add_parser("tamil-voice", help="Tamil reply voice: local (Meta MMS, on this PC) or gemini (Google, "
                        "online; reply text is sent to Google)").add_argument("voice", choices=("local", "gemini"))
    commands.add_parser("english-voice", help="English reply voice: local (Kokoro, on this PC) or gemini (Google, "
                        "online; reply text is sent to Google)").add_argument("voice", choices=("local", "gemini"))
    commands.add_parser("voice-brain", help="Claude model for voice calls only: haiku (fastest), sonnet, or same "
                        "(whatever claude-model is)").add_argument("model", choices=("haiku", "sonnet", "opus", "same"))
    commands.add_parser("voice-debug", help="Keep the last 30 call voice turns on this PC for tuning (on), stop (off), "
                        "or delete them (clear)").add_argument("switch", choices=("on", "off", "clear"))
    devices = commands.add_parser("app-devices", help=f"Phones with the {ASSISTANT_NAME} Android app: list them, remove one "
                                  "(by id), or clear to sign them all out")
    devices.add_argument("device_action", choices=("list", "remove", "clear"))
    devices.add_argument("device_id", nargs="?", default="")
    remote_pin = commands.add_parser("remote-pin", help="Signing in with the call PIN from other devices: on, off, unlock (after too many wrong PINs), or allow "
                                     "(what such a browser may do; paired phones and this PC are unaffected)")
    remote_pin.add_argument("switch", choices=("show", "on", "off", "allow", "unlock"))
    remote_pin.add_argument("grants", nargs="*", help="for allow: any of assistant screen.view screen.input agents pc.power")
    commands.add_parser("voice-lock", help="Answer only your voice on calls (teach it first on the call page: "
                        "Voice lock > Teach my voice); reset forgets the saved voice").add_argument(
        "switch", choices=("on", "off", "reset"))
    commands.add_parser("google-key", help="Store your Google AI Studio key in Windows Credential Manager (hidden).")
    commands.add_parser("google-key-remove")
    commands.add_parser("claude-endpoint", help="Use a local Anthropic-compatible proxy (e.g. http://127.0.0.1:<port>); "
                        "'direct' = api.anthropic.com").add_argument("url")
    args = parser.parse_args()
    settings = state.load_settings()
    if args.action == "vpn":
        return vpn_command(args, parser)
    if args.action == "cloud":
        from jarvis_core.runtime import CLOUD_PROVIDERS, cloud_choice
        from jarvis_core.secret_store import has_secret

        provider = cloud_choice(settings)[0]
        if args.switch == "on" and not has_secret(CLOUD_PROVIDERS[provider][1]):
            parser.error(f"Store a {CLOUD_PROVIDERS[provider][0]} key first "
                         f"({'cloud-key' if provider == 'groq' else 'claude-key'})")
        settings = state.save_settings({"cloud_brain": args.switch == "on"})
    elif args.action == "local-only":
        if args.switch == "show":
            print("Strict local-only mode is " + ("ON" if settings.get("local_only_mode") else "off"))
            return 0
        if args.switch == "off":
            if input("Turn off strict local-only mode? Cloud brains and voices may be used again. Type yes: ").strip().lower() != "yes":
                print("Left on." if settings.get("local_only_mode") else "Left off.")
                return 1
        settings = state.save_settings({"local_only_mode": args.switch == "on"})
        state.audit("local_only", args.switch, {"channel": "cli"})
        print("Strict local-only mode is " + ("ON: " if args.switch == "on" else "off") +
              ("this stays on your PC." if args.switch == "on" else ""))
        return 0
    elif args.action == "claude-endpoint":
        from jarvis_core.runtime import claude_base_url

        url = "" if args.url.strip().casefold() == "direct" else args.url.strip()
        claude_base_url({"claude_base_url": url})  # validates: localhost proxy or https only
        settings = state.save_settings({"claude_base_url": url})
    elif args.action == "claude-model":
        model = {"haiku": "claude-haiku-5-5", "sonnet": "claude-sonnet-5-5", "opus": "claude-opus-5-5",
                 "gpt-sol": "claude-fable-5-dd-los-2.6-tpg"}[args.model]
        if args.model == "gpt-sol" and not settings.get("claude_base_url"):
            parser.error("GPT Sol 6.2 is only available through a proxy (claude-endpoint)")
        settings = state.save_settings({"claude_model": model, "cloud_provider": "claude"})
    elif args.action in ("tamil-voice", "english-voice"):
        from jarvis_core.secret_store import has_secret

        if args.voice == "gemini" and not has_secret("google"):
            parser.error("Store a Google AI Studio key first (google-key)")
        settings = state.save_settings({args.action.replace("-", "_"): args.voice})
    elif args.action == "voice-brain":
        model = {"haiku": "claude-haiku-5-5", "sonnet": "claude-sonnet-5-5", "opus": "claude-opus-5-5",
                 "same": ""}[args.model]
        settings = state.save_settings({"voice_claude_model": model})
    elif args.action == "codex-hook":
        settings = state.save_settings({"codex_approval_hook": args.switch == "on"})
        if args.switch == "off":
            print(f"{ASSISTANT_NAME} won't add the hook again. To remove one already added, edit ~/.codex/hooks.json "
                  "(or run scripts/uninstall.ps1).")
    elif args.action == "voice-debug":
        import shutil

        if args.switch == "clear":
            shutil.rmtree(state.ROOT / "voice-debug", ignore_errors=True)
        else:
            settings = state.save_settings({"voice_debug": args.switch == "on"})
    elif args.action == "app-devices":
        from jarvis_core import app_devices

        if args.device_action == "clear":
            app_devices.revoke_all()
            print("All app devices are signed out. Sign in again with the PIN in the app.")
        elif args.device_action == "remove":
            if not args.device_id or not app_devices.revoke(args.device_id):
                print("No paired device with that id (see: iris-settings app-devices list).")
                return 1
            print("Removed. That device must sign in again with the PIN.")
        else:
            print(json.dumps(app_devices.devices(), indent=2))
        return 0
    elif args.action == "remote-pin":
        from jarvis_core import permissions

        if args.switch == "allow":
            if any(grant not in permissions.REMOTE_WEB_CHOICES for grant in args.grants):
                parser.error("choose from: " + ", ".join(permissions.REMOTE_WEB_CHOICES))
            state.save_settings({"remote_web_grants": list(args.grants)})
        elif args.switch == "unlock":  # callers locked out by wrong PINs may try again
            from jarvis_core import login_guard

            login_guard.LoginGuard().reset()
        elif args.switch != "show":
            state.save_settings({"remote_pin_sign_in": args.switch == "on"})
        now = state.load_settings()
        print(json.dumps({"remote_pin_sign_in": now["remote_pin_sign_in"] is True, "allowed": now["remote_web_grants"]}))
        return 0
    elif args.action == "voice-lock":
        from jarvis_core import voiceprint

        if args.switch == "reset":
            voiceprint.reset()
        elif args.switch == "on" and not voiceprint.enrolled():
            parser.error(f"Teach {ASSISTANT_NAME} your voice first: on the call page, Voice lock > Teach my voice")
        else:
            state.save_settings({"voice_lock": args.switch == "on"})
        print(voiceprint.status())
        settings = state.load_settings()
    elif args.action == "google-key":
        import getpass

        from jarvis_core.secret_store import set_secret

        set_secret("google", getpass.getpass("Google AI Studio key (hidden): "))
        print("Stored in Windows Credential Manager.")
    elif args.action == "google-key-remove":
        from jarvis_core.secret_store import delete_secret

        delete_secret("google")
        settings = state.save_settings({"tamil_voice": "local", "english_voice": "local"})
    elif args.action == "cloud-scope":
        settings = state.save_settings({"cloud_scope": args.scope})
    elif args.action == "cloud-provider":
        settings = state.save_settings({"cloud_provider": args.provider})
    elif args.action == "claude-key":
        import getpass

        from jarvis_core.secret_store import set_secret

        set_secret("anthropic", getpass.getpass("Claude API key (hidden): "))
        print("Stored in Windows Credential Manager.")
        return 0
    elif args.action == "claude-key-remove":
        from jarvis_core.secret_store import delete_secret

        delete_secret("anthropic")
        if settings.get("cloud_provider") == "claude":
            settings = state.save_settings({"cloud_provider": "groq"})
    elif args.action == "cloud-model":
        settings = state.save_settings({"cloud_model": args.model})
    elif args.action == "cloud-key":
        import getpass

        from jarvis_core.secret_store import set_secret

        set_secret("groq", getpass.getpass("Groq API key (hidden): "))
        print("Stored in Windows Credential Manager.")
        return 0
    elif args.action == "cloud-key-remove":
        from jarvis_core.secret_store import delete_secret

        delete_secret("groq")
        settings = state.save_settings({"cloud_brain": False})
    elif args.action == "mode":
        settings = state.set_mode(args.mode)
    elif args.action == "add-root":
        folder = Path(args.folder).resolve(strict=True)
        if not folder.is_dir() or str(folder).startswith("\\\\"):
            parser.error("Choose an existing local folder")
        windows = Path(os.environ["SystemRoot"]).resolve()
        if folder == Path(folder.anchor) or folder == windows or windows in folder.parents:
            parser.error("Drive roots and Windows system folders cannot be approved")
        settings = state.save_settings({"approved_roots": sorted({*settings["approved_roots"], str(folder)})})
    elif args.action == "remove-root":
        target = str(Path(args.folder).resolve())
        settings = state.save_settings({"approved_roots": [item for item in settings["approved_roots"] if item != target]})
    elif args.action == "grant":
        settings = state.save_settings({"grants": sorted({*settings["grants"], args.grant})})
    elif args.action == "revoke":
        settings = state.save_settings({"grants": [item for item in settings["grants"] if item != args.grant]})
    elif args.action == "skills":
        from jarvis_core import skill_store, skills as skill_files

        if args.skill_action == "list":
            built, problems = skill_files.load_all(installed=False)
            extra, extra_problems = skill_store.load_installed()
            for skill in built:
                print(f"  {skill.name:22} built-in")
            for name, record in skill_store.registry().items():
                state_ = "ok" if name in {s.name for s in extra} else "NOT LOADED"
                print(f"  {name:22} v{record['version']}  installed {record['approved'][:10]}  {state_}")
            for problem in problems + extra_problems:
                print("  problem:", problem)
            return 0
        if args.skill_action == "uninstall":
            skill_store.uninstall(args.target)
            print(f"Uninstalled {args.target}.")
            return 0
        details = skill_store.review(args.target)
        print(f"Skill {details['name']} v{details['version']}: {details['description']}")
        for tool in details["tools"]:
            print(f"  can use {tool['name']} ({tool['risk']})")
        print(f"  highest risk among its tools: {details['highest_risk']} (consequential actions still ask you "
              "first; a skill never adds permissions)")
        if details["problems"]:
            print("  cannot install:", "; ".join(details["problems"]))
            return 1
        answer = input("Install it? Type yes to install: ").strip().casefold()
        skill_store.install(args.target, answer == "yes")
        print("Installed.")
        return 0
    elif args.action == "mcp":
        return mcp_command(args)
    elif args.action == "memory":
        return memory_command(args)
    elif args.action in ("backup", "backups", "restore", "update", "rollback"):
        return maintenance_command(args)
    elif args.action == "migrate":
        return migrate_command(args)
    elif args.action == "diagnostics":
        from jarvis_core import diagnostics

        print(diagnostics.build())
        return 0
    elif args.action == "hardware":
        from jarvis_core import hardware

        print(json.dumps(hardware.recommendation(), indent=2))
        return 0
    elif args.action == "local-brain":
        from jarvis_core import models

        if args.provider == "ollama":
            settings = state.save_settings({"local_provider": "ollama"})
            print("Local brain: Ollama.")
        else:
            current = state.load_settings()
            url = args.url or current.get("llamacpp_url", "")
            try:
                url = models.llamacpp_url({"llamacpp_url": url})
                served = models.llamacpp_models(url) if url else []
            except Exception as error:  # noqa: BLE001 - explain, change nothing
                print(f"Not switched: {error}")
                return 1
            model = args.model or (served[0] if len(served) == 1 else "")
            if not url or not model or model not in served:
                print(f"Not switched: give --url and a --model the server serves (it serves: {', '.join(served) or 'nothing'}).")
                return 1
            settings = state.save_settings({"local_provider": "llamacpp", "llamacpp_url": url, "llamacpp_model": model})
            print(f"Local brain: llama.cpp at {url} ({model}). Switch back with: iris-settings local-brain ollama")
    elif args.action == "deep-brain":
        from pathlib import Path

        from jarvis_core import colibri_engine, models

        try:
            if args.deep_action == "off":
                state.save_settings({"deep_brain": "off"})
                colibri_engine.stop()
                print("Deep brain is off.")
            elif args.deep_action == "colibri":
                model = colibri_engine.model_dir({"colibri_model_dir": args.model_dir})
                if model is None:
                    raise RuntimeError("Give --model-dir with an existing Colibri model folder.")
                engine = Path(args.engine_dir).expanduser().resolve() if args.engine_dir else None
                if engine is not None and not engine.is_dir():
                    raise RuntimeError("Give --engine-dir with an existing Colibri engine folder.")
                model_id = args.model_id or model.name
                if not model_id:
                    raise RuntimeError("Give --model-id when the model folder has no name.")
                state.save_settings({
                    "deep_brain": "colibri",
                    "colibri_model_dir": str(model),
                    "colibri_model": model_id,
                    "colibri_dir": str(engine) if engine is not None else "",
                    "colibri_vram_gb": args.vram,
                })
                print("Colibri configured. Run iris-settings deep-brain start.")
            elif args.deep_action == "start":
                colibri_engine.start(state.load_settings())
                print("Colibri is running.")
            elif args.deep_action == "stop":
                colibri_engine.stop()
                print("Colibri stop requested.")
            else:
                current = state.load_settings()
                url = models.colibri_url(current) or "(unset)"
                status = "running" if colibri_engine.running(current) else "not running"
                print(f"Colibri is {status}. URL {url}. Model {current.get('colibri_model') or '(unset)'}.")
        except (RuntimeError, OSError, ValueError) as error:
            print(error)
            return 1
        return 0  # each deep-brain action prints its own result (not the whole settings file)
    elif args.action == "profile":
        settings = state.save_settings({"performance_profile": args.profile})
    elif args.action == "audit":
        for entry in state.recent_audit(args.limit):
            print(json.dumps(entry, ensure_ascii=False))
        return 0
    print(json.dumps(settings, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
