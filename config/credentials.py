"""Windows Credential Manager backed secret storage.

The application never persists API keys in TOML.  Tests and non-Windows
development may inject a different backend through ``CredentialStore``.
"""

from __future__ import annotations

import sys
from dataclasses import dataclass
from typing import Protocol


class CredentialBackend(Protocol):
    def read(self, target: str) -> str: ...
    def write(self, target: str, secret: str) -> None: ...
    def delete(self, target: str) -> None: ...


class WindowsCredentialBackend:
    """Small pywin32 wrapper with no secret values in exceptions or logs."""

    def _module(self):
        if sys.platform != "win32":
            raise RuntimeError("Windows Credential Manager 仅支持 Windows")
        try:
            import win32cred
        except ImportError as exc:
            raise RuntimeError("缺少 pywin32，无法使用 Windows 凭据管理器") from exc
        return win32cred

    def read(self, target: str) -> str:
        win32cred = self._module()
        try:
            item = win32cred.CredRead(target, win32cred.CRED_TYPE_GENERIC, 0)
        except Exception as exc:
            winerror = getattr(exc, "winerror", None)
            if winerror == 1168:  # ERROR_NOT_FOUND
                return ""
            raise RuntimeError(f"读取凭据失败: {target}") from exc
        blob = item.get("CredentialBlob", b"")
        if isinstance(blob, bytes):
            return blob.decode("utf-16-le")
        return str(blob or "")

    def write(self, target: str, secret: str) -> None:
        win32cred = self._module()
        if not secret:
            self.delete(target)
            return
        item = {
            "Type": win32cred.CRED_TYPE_GENERIC,
            "TargetName": target,
            "UserName": "Spoken",
            "CredentialBlob": secret,
            "Persist": win32cred.CRED_PERSIST_LOCAL_MACHINE,
            "Comment": "Spoken API credential",
        }
        try:
            win32cred.CredWrite(item, 0)
        except Exception as exc:
            # Sandboxed/RDP-style Windows sessions may reject machine-persistent
            # credentials with ERROR_NO_SUCH_LOGON_SESSION. Session persistence
            # still survives application restarts and remains encrypted by Windows.
            if getattr(exc, "winerror", None) != 1312:
                raise RuntimeError(f"保存凭据失败: {target}") from exc
            item["Persist"] = win32cred.CRED_PERSIST_SESSION
            try:
                win32cred.CredWrite(item, 0)
            except Exception as fallback_exc:
                raise RuntimeError(f"保存凭据失败: {target}") from fallback_exc

    def delete(self, target: str) -> None:
        win32cred = self._module()
        try:
            win32cred.CredDelete(target, win32cred.CRED_TYPE_GENERIC, 0)
        except Exception as exc:
            if getattr(exc, "winerror", None) != 1168:
                raise RuntimeError(f"删除凭据失败: {target}") from exc


@dataclass
class CredentialStore:
    backend: CredentialBackend

    def get(self, credential_id: str) -> str:
        return self.backend.read(credential_id) if credential_id else ""

    def has(self, credential_id: str) -> bool:
        return bool(self.get(credential_id))

    def set(self, credential_id: str, secret: str) -> None:
        if not credential_id:
            raise ValueError("credential_id 不能为空")
        self.backend.write(credential_id, secret)

    def delete(self, credential_id: str) -> None:
        if credential_id:
            self.backend.delete(credential_id)


def get_default_store() -> CredentialStore:
    return CredentialStore(WindowsCredentialBackend())
