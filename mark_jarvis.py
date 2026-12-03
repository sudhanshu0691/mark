"""Experimental MARK UI adapter for the pinned JARVIS backend."""
from __future__ import annotations

import asyncio
import os
import secrets
import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent
UPSTREAM = ROOT / "vendor" / "jarvis"
os.environ.setdefault("JARVIS_DATA_DIR", str(ROOT / "data" / "jarvis_backend"))


def main():
    if not (UPSTREAM / "src" / "jarvis" / "gateway.py").is_file():
        raise SystemExit("Initialize the backend: git submodule update --init --recursive")
    sys.path.insert(0, str(UPSTREAM / "src"))
    from jarvis.gateway import Hub
    from jarvis import secrets as credentials
    from jarvis.config import DEFAULT_SETTINGS
    from copy import deepcopy

    from mark_ui_bridge import MigratedUI
    ui = MigratedUI()
    stopped = threading.Event()

    class MarkHub(Hub):
        def __init__(self):
            super().__init__(secrets.token_urlsafe(32))
            self.parts = []
            self.task_ids = {}
            self.approvals = set()

        async def approve(self, message):
            key = message["approval_id"]
            try:
                allowed = await ui.confirm_action(message["tool"], message.get("args", {}))
                self.orchestrator.resolve_approval(key, "allow" if allowed else "deny", False)
            except Exception:
                self.orchestrator.resolve_approval(key, "deny", False)

        async def broadcast(self, message):
            await super().broadcast(message)
            kind = message.get("type")
            if kind == "state":
                state = message.get("state")
                ui.set_state("THINKING" if state in ("thinking", "acting", "awaiting_approval") else
                             "MUTED" if ui.muted else "LISTENING")
                if state == "idle":
                    ui.set_llm_provider("sleep")
            elif kind == "assistant.start":
                self.parts = []
                ui.set_llm_provider(message.get("provider", "unknown"))
            elif kind == "assistant.delta":
                self.parts.append(str(message.get("text", "")))
            elif kind == "assistant.done":
                text = "".join(self.parts).strip()
                self.parts = []
                if text and not message.get("cancelled"):
                    ui.write_log("MARK: " + text)
            elif kind == "voice.session" and message.get("state") == "final":
                text = str(message.get("text", "")).strip()
                if text and not ui.muted and not self.orchestrator.busy:
                    ui.write_log("You: " + text)
                    await self.orchestrator.submit(text)
                else:
                    self._speak_reply = False
            elif kind == "voice.level" and not ui.muted:
                ui.set_level(float(message.get("level", 0)))
            elif kind == "approval.request":
                task = asyncio.create_task(self.approve(message))
                self.approvals.add(task)
                task.add_done_callback(self.approvals.discard)
            elif kind == "error":
                ui.write_log("SYS: " + str(message.get("message", "Backend error")))
            elif kind == "tool.start":
                self.task_ids[message.get("call_id")] = ui.task_start(str(message.get("tool", "")))
            elif kind == "tool.end":
                status = str(message.get("status", ""))
                tid = self.task_ids.pop(message.get("call_id"), None)
                if tid is not None:
                    ui.task_end(tid, status + (": " + str(message["error"]) if message.get("error") else ""))

    def worker():
        async def serve():
            hub = MarkHub()
            try:
                settings = hub.store.get_settings()
                if not settings.get("onboarding_complete"):
                    voice = deepcopy(DEFAULT_SETTINGS["voice"])
                    voice.update(wake_word=True, wake_listen=True, stt_model="base",
                                 tts_engine="edge_tts", tts_cloud_voice="hi-IN-MadhurNeural",
                                 speak=False, wake_keys="")
                    routing = deepcopy(DEFAULT_SETTINGS["routing"])
                    routing.update(mode="auto", order=["groq", "gemini", "openrouter", "openai", "anthropic", "nvidia"])
                    for key, value in {"assistant_name": "MARK", "privacy_mode": "cloud",
                                       "routing": routing, "voice": voice, "onboarding_complete": True}.items():
                        hub.store.replace_setting(key, value)
                for provider in ("groq", "gemini", "openrouter", "openai", "anthropic", "nvidia"):
                    key = os.environ.get(provider.upper() + "_API_KEY")
                    if not key and not credentials.get_key(provider) and provider in ("groq", "gemini"):
                        from core.secrets import get_secret
                        key = get_secret(provider)
                    if key:
                        credentials.set_key(provider, key)
                await hub.start()
                from jarvis.tools.registry import REGISTRY
                ui.plugin_manager = type("RegistryView", (), {"describe": lambda self: "\\n".join(sorted(REGISTRY))})()
                ui.set_state_info(tools_total=len(REGISTRY), plugins_ok="—", session="connected")
                ui.set_gemini_live_state("READY")
                ui.on_new_conversation = lambda: hub.call_soon(hub.orchestrator.new_conversation)
                ui.on_provider_refresh = lambda: hub.call_soon(hub.refresh_providers)
                for item in await hub.orchestrator.history_payload():
                    ui.write_log(("You: " if item["role"] == "user" else "MARK: ") + item["text"])
                def submit(text):
                    async def run():
                        if hub.orchestrator.busy:
                            ui.write_log("SYS: Previous request is still running.")
                            return
                        hub._speak_reply = True
                        await hub.orchestrator.submit(text)
                    hub.call_soon(run)
                ui.on_text_command = submit
                ui.on_interrupt = lambda: hub.call_soon(hub.orchestrator.cancel)
                ui.write_log("SYS: JARVIS backend connected to MARK UI.")
                ui.set_state("LISTENING")
                previous_mute = None
                while not stopped.is_set():
                    muted = bool(ui.muted)
                    if muted != previous_mute:
                        await hub.set_wake_word(not muted)
                        previous_mute = muted
                    await asyncio.sleep(0.15)
            finally:
                for task in list(hub.approvals):
                    task.cancel()
                await hub.stop()
        try:
            asyncio.run(serve())
        except Exception as exc:
            ui.write_log("SYS: Migration backend failed: " + type(exc).__name__)
            ui.set_state("SLEEPING")

    ui.on_runtime_stop = stopped.set
    thread = threading.Thread(target=worker, name="mark-jarvis-runtime", daemon=True)
    thread.start()
    try:
        ui.mainloop()
    finally:
        stopped.set()
        thread.join(timeout=15)


if __name__ == "__main__":
    main()
