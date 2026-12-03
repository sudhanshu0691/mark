"""UI-only compatibility overrides for the staged JARVIS runtime."""
from PySide6.QtWidgets import QInputDialog, QLineEdit, QMessageBox
from ui import MarkUI

class MigratedUI(MarkUI):
    on_new_conversation = None
    on_provider_refresh = None

    def _configure_key(self):
        from jarvis import secrets
        provider, accepted = QInputDialog.getItem(
            self, "AI credentials", "Provider", ["groq", "gemini", "openrouter", "openai", "anthropic", "nvidia"], 0, False)
        if not accepted:
            return
        key, accepted = QInputDialog.getText(self, "AI credentials", provider + " API key:", QLineEdit.EchoMode.Password)
        if accepted and key.strip():
            try:
                secrets.set_key(provider, key.strip())
                if self.on_provider_refresh:
                    self.on_provider_refresh()
                QMessageBox.information(self, "Saved", "Credential saved to the new backend.")
            except Exception:
                QMessageBox.critical(self, "Credential error", "Could not save credentials.")

    def _prompt_reconfig_ui(self):
        self._configure_key()

    def _clear_history(self):
        if QMessageBox.question(self, "New conversation", "Start a fresh conversation? Existing saved history will be retained.",
                                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                QMessageBox.StandardButton.No) == QMessageBox.StandardButton.Yes:
            if self.on_new_conversation:
                self.on_new_conversation()
                self.chat.clear()

    def _paint_llm_provider(self, provider):
        super()._paint_llm_provider(provider)
        self.gemini_live_label.setText("BACKEND - " + ("CONNECTED" if self._gemini_live_state == "READY" else "OFFLINE"))

    def set_llm_provider(self, provider):
        provider = str(provider).lower().strip()
        if provider not in self._llm_labels and provider != "sleep":
            self._llm_provider = provider
            self._post(lambda: self.gemini_live_label.setText("BACKEND - " + provider.upper()))
        else:
            super().set_llm_provider(provider)
