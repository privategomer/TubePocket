"""GTK setup, browser pairing and maintenance for the TubePocket launcher."""

from pathlib import Path
import subprocess
from threading import Thread

from launcher import APP_ID, ERRORS, PAIRING_SCRIPT, SetupError


TAMPERMONKEY = 'https://addons.mozilla.org/firefox/addon/tampermonkey/'


def run(installation):
    try:
        import gi
        gi.require_version('Gdk', '3.0')
        gi.require_version('Gtk', '3.0')
        from gi.repository import Gdk, Gio, GLib, Gtk
    except (ImportError, ValueError) as exc:
        raise SetupError('Reinstall TubePocket to restore Python GTK 3 and the desktop dependencies.') from exc

    class Assistant(Gtk.Application):
        def __init__(self):
            super().__init__(application_id=APP_ID)
            self.window = None
            self.root = None
            self.busy = False

        def do_activate(self):
            if self.window is not None:
                self.window.present()
                return
            self.window = Gtk.ApplicationWindow(application=self, title='TubePocket')
            self.window.set_default_size(530, -1)
            self.window.set_icon_name(APP_ID)
            self.window.connect('delete-event', lambda *_: self.busy)
            self.layout = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14, margin=24)
            self.window.add(self.layout)
            self.heading = Gtk.Label(xalign=0)
            self.layout.pack_start(self.heading, False, False, 0)
            self.instructions = Gtk.Label(xalign=0, wrap=True, max_width_chars=62, selectable=True)
            self.layout.pack_start(self.instructions, False, False, 0)
            self.actions = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
            self.layout.pack_start(self.actions, False, False, 0)
            self.status = Gtk.Label(xalign=0, wrap=True, max_width_chars=62, selectable=True)
            self.layout.pack_start(self.status, False, False, 0)
            self.home()
            self.window.show_all()
            if self.root is not None:
                self.check_on_launch()

        def page(self, title, instructions):
            self.heading.set_markup(f'<span size="x-large" weight="bold">{title}</span>')
            self.instructions.set_text(instructions)
            self.status.set_text('')
            for widget in self.actions.get_children():
                widget.destroy()

        def button(self, title, callback, *, primary=False):
            widget = Gtk.Button(label=title, halign=Gtk.Align.START)
            widget.connect('clicked', lambda _: callback())
            if primary:
                widget.get_style_context().add_class('suggested-action')
                widget.set_can_default(True)
            self.actions.pack_start(widget, False, False, 0)
            widget.show()
            if primary:
                widget.grab_default()
                widget.grab_focus()

        def home(self):
            self.root = None
            try:
                selection, candidate = installation.candidates()
            except ERRORS as exc:
                self.page('Check the installation', 'TubePocket could not read your current setup.')
                self.button('Try again', self.home, primary=True)
                self.status.set_text(str(exc))
                return
            if selection:
                root = selection.root
                if selection.phase == 'active':
                    self.pairing(root)
                elif selection.phase == 'removing':
                    self.page('Finish removal', f'TubePocket is removing its helper registration for {root}.')
                    self.button('Finish removal', self.remove, primary=True)
                else:
                    label = 'Set up again' if selection.phase == 'removed' else 'Finish setup'
                    self.page(label, f'TubePocket will use your installation at {root}.')
                    self.button(label, self.setup, primary=True)
            elif candidate:
                self.page('Use your existing installation',
                          f'TubePocket found {candidate}. Continue to use its pairing, settings and history.')
                self.button('Use this installation', lambda: self.setup(candidate), primary=True)
            else:
                self.page('Set up TubePocket',
                          'Set up the local helper and paired script for Firefox. '
                          'If you have used TubePocket before, choose your existing installation to keep its data.')
                self.button('Set up TubePocket', self.setup, primary=True)
                self.button('Choose existing installation…', self.choose)

        def background(self, function, finish, message):
            self.busy = True
            self.hold()
            self.actions.set_sensitive(False)
            self.status.set_text(message)

            def work():
                try:
                    result = function()
                except ERRORS as exc:
                    GLib.idle_add(done, False, str(exc))
                else:
                    GLib.idle_add(done, True, result)

            def done(success, result):
                self.busy = False
                self.actions.set_sensitive(True)
                if success:
                    finish(result)
                else:
                    self.status.set_text(result)
                self.release()
                return GLib.SOURCE_REMOVE

            Thread(target=work, daemon=True).start()

        def setup(self, existing=None):
            self.background(lambda: installation.setup(existing), self.installed, 'Setting up TubePocket…')

        def choose(self):
            dialog = Gtk.FileChooserNative(title='Choose the existing TubePocket folder',
                                           transient_for=self.window, action=Gtk.FileChooserAction.SELECT_FOLDER,
                                           accept_label='Use this folder', cancel_label='Cancel')
            response = dialog.run()
            filename = dialog.get_filename()
            dialog.destroy()
            if response == Gtk.ResponseType.ACCEPT and filename:
                self.setup(Path(filename))

        def installed(self, result):
            root, codecs, timer_warning = result
            self.pairing(root)
            messages = []
            if codecs:
                names = ', '.join(codecs)
                messages.append(f'Your FFmpeg lacks decoders for {names}. TubePocket may be unable to verify '
                                'or process videos that use those formats. Contact your distribution for supported codecs.')
            if timer_warning:
                messages.append(timer_warning)
            self.status.set_text('\n'.join(messages))
            self.check_on_launch()

        def check_on_launch(self):
            # The background check is due-gated by the updater and shares the
            # same user registration and lock as the timer.
            try:
                subprocess.Popen(['/usr/bin/tubepocket', '--check-updates'], start_new_session=True,
                                 stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            except OSError:
                self.status.set_text('Open Settings → Updates in TubePocket to check for an update.')

        def pairing(self, root):
            self.root = root
            self.page('Connect Firefox',
                      'Install Tampermonkey in Firefox. Open its dashboard and create a new userscript, '
                      'or edit the existing TubePocket entry. Paste the complete paired script and save it.\n\n'
                      'Reload your tabs, choose Tampermonkey → Open TubePocket, then check the connection, '
                      'download folder and permissions in Settings.\n\n'
                      f'{root / PAIRING_SCRIPT}')
            self.button('Get Tampermonkey for Firefox', self.open_tampermonkey)
            self.button('Copy paired script', self.copy_script, primary=True)
            self.button('Repair installation', self.repair)
            self.button('Remove TubePocket…', self.confirm_removal)

        def open_tampermonkey(self):
            try:
                firefox = Path('/usr/bin/firefox')
                if firefox.is_file():
                    subprocess.Popen([str(firefox), TAMPERMONKEY], start_new_session=True)
                else:
                    Gio.AppInfo.launch_default_for_uri(TAMPERMONKEY, None)
            except (OSError, GLib.Error):
                self.status.set_text(f'Open {TAMPERMONKEY} in Firefox.')

        def copy_script(self):
            try:
                path = self.root/PAIRING_SCRIPT
                if path.resolve() != path or not path.is_file() or path.stat().st_size > 8 * 1024 * 1024:
                    raise SetupError('The paired script is unavailable. Choose Repair installation and try again.')
                text = path.read_text(encoding='utf-8')
                Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD).set_text(text, -1)
                self.status.set_text('Paired script copied. Paste it into Tampermonkey before closing this window.')
            except ERRORS as exc:
                self.status.set_text(str(exc))

        def repair(self):
            self.background(installation.repair, self.installed, 'Checking the installation and paired script…')

        def confirm_removal(self):
            dialog = Gtk.MessageDialog(transient_for=self.window, modal=True, message_type=Gtk.MessageType.QUESTION,
                                       text='Stop and remove TubePocket?')
            dialog.format_secondary_text('Finish or pause your queue first. Your private data and downloads will '
                                         'stay available for reinstallation. After removal, uninstall the '
                                         'system package and remove the TubePocket entry from Tampermonkey.')
            dialog.add_button('Cancel', Gtk.ResponseType.CANCEL)
            dialog.add_button('Remove TubePocket', Gtk.ResponseType.ACCEPT)
            dialog.set_default_response(Gtk.ResponseType.CANCEL)
            response = dialog.run()
            dialog.destroy()
            if response == Gtk.ResponseType.ACCEPT:
                self.remove()

        def remove(self):
            self.background(installation.remove, self.removed, 'Stopping the helper and removing its registration…')

        def removed(self, root):
            self.root = None
            self.page('Helper removed', f'Your private installation remains at {root}. You can now uninstall the '
                      'TubePocket package in your system software installer and remove the Tampermonkey entry.')
            self.button('Close', self.window.close, primary=True)

    return Assistant().run([])
