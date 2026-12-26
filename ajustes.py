from __future__ import annotations

import json
import threading
import urllib.error
import urllib.request
import webbrowser
from tkinter import messagebox

import customtkinter as ctk

from control_monitores import APP_VERSION, _parse_hhmm
from graficos import small

GITHUB_LATEST_RELEASE_API = "https://api.github.com/repos/EnriqueBDeL/Lantern-Monitor-Controller/releases/latest"
GITHUB_RELEASES_URL = "https://github.com/EnriqueBDeL/Lantern-Monitor-Controller/releases"


def _parse_version(version_str: str) -> tuple[int, ...]:
    cleaned = version_str.strip().lstrip("vV")
    parts = []
    for part in cleaned.split("."):
        digits = "".join(ch for ch in part if ch.isdigit())
        parts.append(int(digits) if digits else 0)
    return tuple(parts)

class SettingsWindow(ctk.CTkToplevel):
    def __init__(self, app):
        super().__init__(app)
        self.app = app
        self.title("Ajustes")
        self.resizable(False, False)
        self._fit_window()
        self.after(100, self._bring_to_front)
        box = ctk.CTkScrollableFrame(self, fg_color="transparent")
        box.pack(fill="both", expand=True, padx=8, pady=8)
        self.box = box
        self.switch_vars = {}

        self.section("Barras de control")
        self.switch("Barra combinada (mueve todos a la vez)", "show_master")
        self.switch("Barras individuales (una por monitor)", "show_individual")
        self.switch("Mostrar contraste", "show_contrast")
        self.switch("Iniciar con Windows", "launch_at_startup")
        self.switch(
            "Mantener en segundo plano",
            "background_mode",
            "Al cerrar la ventana, la aplicación seguirá disponible en la bandeja del sistema.",
        )

        self.section("Varios monitores DDC/CI")
        self.switch("Soporte para varios monitores DDC", "multi_ddc",
                    "Desactivado: solo se usa el primer monitor DDC detectado.")
        row = ctk.CTkFrame(box, fg_color="transparent")
        row.pack(fill="x", padx=8, pady=(6, 0))
        ctk.CTkButton(row, text="Buscar monitores de nuevo", width=190,
                      command=app.scan_ddc).pack(side="left")
        self.scan_label = small(row, text="")
        self.scan_label.pack(side="left", padx=10)

        self.section("Monitores detectados")
        self.devices_frame = ctk.CTkFrame(box, fg_color="transparent")
        self.devices_frame.pack(fill="x")
        self.build_devices()

        self.section("Brillo al iniciar y franjas horarias")
        startup_options = [
            ("last", "Última configuración manual"),
            ("default50", "Todo al 50%"),
            ("schedule", "Franjas horarias"),
        ]
        self.startup_vars = {}
        current_mode = app.cfg.get("startup_mode")

        def toggle_startup(selected_key):
            if not self.startup_vars[selected_key].get():
                self.startup_vars[selected_key].set(True)
                return
            for k, v in self.startup_vars.items():
                if k != selected_key:
                    v.set(False)
            app.cfg.set("startup_mode", selected_key)
            self._update_schedule_visibility()
            if selected_key == "schedule":
                app.apply_schedule_now()

        for key, label in startup_options:
            var = ctk.BooleanVar(value=(current_mode == key))
            self.startup_vars[key] = var
            ctk.CTkSwitch(
                box, text=label, variable=var,
                command=lambda k=key: toggle_startup(k),
            ).pack(anchor="w", padx=8, pady=4)

        self.schedule_wrapper = ctk.CTkFrame(box, fg_color="transparent")
        self.schedule_wrapper.pack(fill="x")
        self.schedule_container = ctk.CTkFrame(self.schedule_wrapper, fg_color="transparent")
        self.schedule_container.pack(fill="x", pady=(4, 0))
        small(
            self.schedule_container,
            text="El brillo se ajustará automáticamente según la hora.",
        ).pack(fill="x", padx=12)

        add_row = ctk.CTkFrame(self.schedule_container, fg_color="transparent")
        add_row.pack(fill="x", padx=8, pady=(8, 4))
        small(add_row, text="Inicio:").pack(side="left")
        self.sched_start = ctk.CTkEntry(add_row, width=62, placeholder_text="08:00")
        self.sched_start.pack(side="left", padx=(4, 8))
        small(add_row, text="Fin:").pack(side="left")
        self.sched_end = ctk.CTkEntry(add_row, width=62, placeholder_text="20:00")
        self.sched_end.pack(side="left", padx=(4, 8))
        small(add_row, text="Brillo %:").pack(side="left")
        self.sched_brightness = ctk.CTkEntry(add_row, width=52, placeholder_text="70")
        self.sched_brightness.pack(side="left", padx=(4, 8))
        self.sched_add_btn = ctk.CTkButton(add_row, text="+ Añadir", width=80, command=self.add_schedule)
        self.sched_add_btn.pack(side="right")

        self.sched_error = small(self.schedule_container, text="")
        self.sched_error.pack(fill="x", padx=12)
        self.schedules_frame = ctk.CTkFrame(self.schedule_container, fg_color="transparent")
        self.schedules_frame.pack(fill="x")
        self.build_schedules()
        self._update_schedule_visibility()

        self.section("Apariencia")
        names = {"System": "Sistema", "Light": "Claro", "Dark": "Oscuro"}
        inverse = {v: k for k, v in names.items()}
        seg = ctk.CTkSegmentedButton(
            box, values=list(names.values()),
            command=lambda v: (
                ctk.set_appearance_mode(inverse[v]),
                app.cfg.set("theme", inverse[v]),
                self.after(50, lambda: self.winfo_exists() and (self.lift(), self.focus_force())),
            ))
        seg.set(names[app.cfg.get("theme")])
        seg.pack(padx=8, pady=4, anchor="w")

        self.section("Actualizaciones")
        self.switch("Buscar actualizaciones automáticamente al abrir", "auto_check_updates")
        upd_row = ctk.CTkFrame(box, fg_color="transparent")
        upd_row.pack(fill="x", padx=8, pady=(6, 2))
        self.update_btn = ctk.CTkButton(
            upd_row, text="Buscar actualizaciones", width=170,
            command=self.check_updates,
        )
        self.update_btn.pack(side="left")
        self.update_label = small(upd_row, text="")
        self.update_label.pack(side="left", padx=10)

        ver_row = ctk.CTkFrame(box, fg_color="transparent")
        ver_row.pack(fill="x", padx=8, pady=(16, 6))
        small(ver_row, text=f"Versión: {APP_VERSION}").pack(side="left")

        self.after_idle(self._fit_window)

    def _bring_to_front(self):
        if not self.winfo_exists():
            return
        self.attributes("-topmost", True)
        self.lift()
        self.focus_force()
        self.after(300, lambda: self.winfo_exists() and self.attributes("-topmost", False))

    def _fit_window(self):
        self.update_idletasks()
        max_height = int(self.winfo_screenheight() * 0.85)
        height = min(580, max_height)
        x = max(0, (self.winfo_screenwidth() - 480) // 2)
        y = max(0, (self.winfo_screenheight() - height) // 2)
        self.geometry(f"480x{height}+{x}+{y}")

    def check_updates(self):
        self.update_btn.configure(state="disabled")
        self.update_label.configure(text="Comprobando actualizaciones…")

        def work():
            try:
                req = urllib.request.Request(
                    GITHUB_LATEST_RELEASE_API,
                    headers={"User-Agent": "Lantern-Monitor-Controller"},
                )
                with urllib.request.urlopen(req, timeout=8) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                latest_tag = data.get("tag_name", "")
                release_url = data.get("html_url") or GITHUB_RELEASES_URL
                self.after(0, lambda: self._on_update_checked(latest_tag, release_url, None))
            except urllib.error.HTTPError as err:
                msg = "No hay versiones publicadas todavía." if err.code == 404 else f"Error HTTP {err.code}"
                self.after(0, lambda m=msg: self._on_update_checked("", GITHUB_RELEASES_URL, m))
            except Exception as err:
                self.after(0, lambda e=str(err): self._on_update_checked("", GITHUB_RELEASES_URL, e))

        threading.Thread(target=work, daemon=True).start()

    def _on_update_checked(self, latest_tag: str, release_url: str, error: str | None):
        if not self.winfo_exists():
            return
        self.update_btn.configure(state="normal")
        if error:
            self.update_label.configure(text=f"No se pudo comprobar: {error}")
            return
        if not latest_tag:
            self.update_label.configure(text="No se encontró información de versión.")
            return
        if _parse_version(latest_tag) > _parse_version(APP_VERSION):
            self.update_label.configure(text=f"Nueva versión disponible: {latest_tag}")
            if messagebox.askyesno(
                "Actualización disponible",
                f"Hay una nueva versión disponible ({latest_tag}).\n"
                f"Versión actual: {APP_VERSION}\n\n"
                "¿Deseas abrir la página de descarga para actualizar?",
                parent=self,
            ):
                webbrowser.open(release_url)
        else:
            self.update_label.configure(text=f"Tienes la última versión ({APP_VERSION}).")
            messagebox.showinfo(
                "Sin actualizaciones",
                f"Ya tienes la última versión instalada ({APP_VERSION}).",
                parent=self,
            )

    def section(self, text):
        ctk.CTkLabel(self.box, text=text, font=ctk.CTkFont(size=14, weight="bold"),
                     anchor="w").pack(fill="x", padx=8, pady=(16, 6))

    def switch(self, text, key, hint=None):
        var = ctk.BooleanVar(value=self.app.cfg.get(key))
        self.switch_vars[key] = var

        def toggled():
            enabled = var.get()
            if key == "launch_at_startup":
                try:
                    self.app.set_startup(enabled)
                except OSError as error:
                    var.set(not enabled)
                    self.app.footer.configure(text=f"No se pudo cambiar el inicio automático: {error}")
                    return
            if key == "show_master" and enabled:
                self.app.cfg.data["show_individual"] = False
                self.switch_vars["show_individual"].set(False)
            elif key == "show_individual" and enabled:
                self.app.cfg.data["show_master"] = False
                self.switch_vars["show_master"].set(False)
            self.app.cfg.set(key, enabled)
            self.app.rebuild()
            if key == "multi_ddc":
                self.build_devices()

        ctk.CTkSwitch(self.box, text=text, variable=var, command=toggled).pack(anchor="w", padx=8, pady=4)
        if hint:
            small(self.box, text=hint).pack(fill="x", padx=12)

    def build_devices(self):
        for w in self.devices_frame.winfo_children():
            w.destroy()
        if not self.app.devices:
            small(self.devices_frame, text="Buscando monitores…").pack(fill="x", padx=8)
        for d in self.app.devices:
            row = ctk.CTkFrame(self.devices_frame, corner_radius=10)
            row.pack(fill="x", padx=8, pady=4)
            locked = d.ddc_index not in (None, 0) and not self.app.cfg.get("multi_ddc")
            var = ctk.BooleanVar(value=d.settings["enabled"])

            def toggled(d=d, var=var):
                d.settings["enabled"] = var.get()
                self.app.cfg.save()
                self.app.rebuild()

            ctk.CTkSwitch(row, text="", width=46, variable=var, command=toggled,
                          state="disabled" if locked else "normal").pack(side="left", padx=(10, 4), pady=8)
            entry = ctk.CTkEntry(row, width=210)
            entry.insert(0, d.name)
            entry.pack(side="left", padx=4)

            def rename(*_args, d=d, entry=entry):
                del _args
                d.settings["name"] = entry.get().strip() or d.default_name
                self.app.cfg.save()
                self.app.refresh()

            entry.bind("<Return>", rename)
            entry.bind("<FocusOut>", rename)
            small(row, text=d.protocol + ("  (desactivado)" if locked else "")).pack(side="right", padx=10)

    def _update_schedule_visibility(self):
        state = "normal" if self.app.cfg.get("startup_mode") == "schedule" else "disabled"
        for widget in (self.sched_start, self.sched_end, self.sched_brightness, self.sched_add_btn):
            widget.configure(state=state)
        for row in self.schedules_frame.winfo_children():
            for child in row.winfo_children():
                if isinstance(child, ctk.CTkButton):
                    child.configure(state=state)

    def build_schedules(self):
        for w in self.schedules_frame.winfo_children():
            w.destroy()
        schedules = self.app.cfg.get("schedules")
        if not schedules:
            small(self.schedules_frame, text="No hay franjas horarias configuradas.").pack(fill="x", padx=12, pady=2)
            return
        for idx, slot in enumerate(schedules):
            row = ctk.CTkFrame(self.schedules_frame, corner_radius=10)
            row.pack(fill="x", padx=8, pady=3)
            ctk.CTkLabel(
                row,
                text=f"{slot.get('start', '--:--')}  -  {slot.get('end', '--:--')}   |   Brillo: {slot.get('brightness', 50)}%",
                anchor="w",
            ).pack(side="left", padx=10, pady=6)
            ctk.CTkButton(
                row, text="✕", width=32, fg_color="transparent", border_width=1,
                text_color=("gray10", "gray90"),
                state="normal" if self.app.cfg.get("startup_mode") == "schedule" else "disabled",
                command=lambda i=idx: self.remove_schedule(i),
            ).pack(side="right", padx=8, pady=4)

    def add_schedule(self):
        start = self.sched_start.get().strip()
        end = self.sched_end.get().strip()
        b_str = self.sched_brightness.get().strip()
        if _parse_hhmm(start) is None or _parse_hhmm(end) is None:
            self.sched_error.configure(text="Formato de hora inválido. Usa HH:MM (ej. 08:00).")
            return
        try:
            brightness = int(b_str)
            if not 0 <= brightness <= 100:
                raise ValueError
        except ValueError:
            self.sched_error.configure(text="El brillo debe ser un número entre 0 y 100.")
            return
        self.sched_error.configure(text="")
        schedules = list(self.app.cfg.get("schedules"))
        schedules.append({"start": start, "end": end, "brightness": brightness})
        self.app.cfg.set("schedules", schedules)
        self.sched_start.delete(0, "end")
        self.sched_end.delete(0, "end")
        self.sched_brightness.delete(0, "end")
        self.build_schedules()
        if self.app.cfg.get("startup_mode") == "schedule":
            self.app.apply_schedule_now()

    def remove_schedule(self, index: int):
        schedules = list(self.app.cfg.get("schedules"))
        if 0 <= index < len(schedules):
            schedules.pop(index)
            self.app.cfg.set("schedules", schedules)
            self.build_schedules()
            if self.app.cfg.get("startup_mode") == "schedule":
                self.app.apply_schedule_now()
