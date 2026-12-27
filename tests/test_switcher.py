import importlib.util
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
spec=importlib.util.spec_from_file_location('switcher', Path(__file__).parents[1]/'switcher.py')
s=importlib.util.module_from_spec(spec);spec.loader.exec_module(s)
class Test(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup); h=Path(self.tmp.name)
  c=h/'config';d=h/'data';state=h/'state';sysdata=h/'system'
  self.p=patch.multiple(s,HOME=h,CONFIG=c,DATA=d,STATE=state,ROOTS=[d,sysdata],MENU=c/'omarchy/extensions/omarchy-menu.jsonc',SHELL=c/'omarchy/shell.json',BINDINGS=c/'hypr/bindings.lua',PORTAL=c/'xdg-desktop-portal/hyprland-portals.conf',MIMEFILE=c/'mimeapps.list',DBUSDIR=d/'dbus-1/services',SERVICE=d/'dbus-1/services'/f'{s.BUS}.service')
  self.p.start();self.addCleanup(self.p.stop)
  s.write(s.SHELL,json.dumps({'plugins':[{'id':s.ID}]}))
  s.write(s.BINDINGS,'-- My binds\no.bind("SUPER + T", "Terminal", "kitty")\n')
  s.write(s.PORTAL,'[preferred]\ndefault=hyprland;gtk\norg.freedesktop.impl.portal.Secret=gnome-keyring\n'+s.PICKER+'=folio;gtk\n')
  s.write(s.MIMEFILE,'[Default Applications]\ninode/directory=folio.desktop;\ntext/plain=plain.desktop;\n')
  for key,(_,exe,desktop,portal,names) in s.MANAGERS.items():
   s.write(sysdata/'applications'/desktop,'[Desktop Entry]\nType=Application\nMimeType=inode/directory;\nExec='+exe+' %U\n')
   s.write(sysdata/'dbus-1/services'/names[0],f'[D-BUS Service]\nName={s.BUS}\nExec={dict(folio="/usr/bin/folio --file-manager-service",strata="/usr/bin/strata --gapplication-service",flea="/usr/lib/flea/flea-filemanager1",nautilus="/usr/bin/nautilus --gapplication-service")[key]}\n')
   s.write(sysdata/'xdg-desktop-portal/portals'/(portal+'.portal'),'[portal]\nInterfaces='+s.PICKER+';\n')
  self.patch_cmd=patch.object(s.shutil,'which',side_effect=lambda x: x if x.startswith("/") else "/usr/bin/"+x)
  self.patch_cmd.start();self.addCleanup(self.patch_cmd.stop)
  self.patch_refresh=patch.multiple(s,confirm=lambda msg:True,notify=lambda x:None,query=lambda:s.ini(s.read(s.MIMEFILE)).get('Default Applications',s.MIME).rstrip(';'))
  self.patch_refresh.start();self.addCleanup(self.patch_refresh.stop)
 def test_register_idempotent(self):
  base='{\n // Keep this, including punctuation { }\n "personal":{"label":"notes"},\n}\n'
  s.write(s.MENU,base);s.register();a=s.read(s.MENU);s.register();self.assertEqual(a,s.read(s.MENU));self.assertEqual(s.remove_block(a,s.START,s.END),base)
  self.assertEqual(len([k for k in s.parse_jsonc(a) if k.startswith(s.PREFIX)]),14)
 def test_empty(self):
  base='{}';s.write(s.MENU,base);s.register();self.assertEqual(len(s.parse_jsonc(s.read(s.MENU))),14);self.assertEqual(s.remove_block(s.read(s.MENU),s.START,s.END),base)
 def test_switch_and_restore(self):
  base={p:s.read(p) for p in (s.MIMEFILE,s.BINDINGS,s.PORTAL,s.SERVICE)}
  for key in ('flea','strata','nautilus','folio'):
   s.change(key);self.assertEqual(s.query(),s.MANAGERS[key][2]);self.assertIn('text/plain=plain.desktop;',s.read(s.MIMEFILE));self.assertEqual(s.read(s.BINDINGS).count(s.BSTART),1)
   self.assertIn(s.PICKER+'='+s.portal_backend(key),s.read(s.PORTAL))
  s.change();self.assertIsNone(s.get_state())
  self.assertEqual({p:s.read(p) for p in base},base)
 def test_rollback_failed_mime_query(self):
  base={p:s.read(p) for p in (s.MIMEFILE,s.BINDINGS,s.PORTAL,s.SERVICE)}
  with patch.object(s,'query',return_value='different.desktop'):
   with self.assertRaises(RuntimeError):s.change('flea')
  self.assertEqual({p:s.read(p) for p in base},base);self.assertIsNone(s.get_state())
 def test_restore_refuses_drift(self):
  s.change('flea');s.write(s.BINDINGS,s.read(s.BINDINGS)+'-- new personal binding\n')
  with self.assertRaises(RuntimeError):s.change()
  self.assertEqual(s.query(),s.MANAGERS['flea'][2])
 def test_existing_binding_refusal(self):
  s.write(s.BINDINGS,'o.rebind("SUPER + SHIFT + F","My files","other")\n')
  with self.assertRaises(RuntimeError):s.plan("flea")
  self.assertIsNone(s.get_state())
 def test_conflict_service(self):
  rival=s.DBUSDIR/'io.github.lgse.Strata.FileManager1.service';original=f'[D-BUS Service]\nName={s.BUS}\nExec=/usr/bin/strata --gapplication-service\n';s.write(rival,original)
  s.change('flea');self.assertFalse(rival.exists());s.change();self.assertEqual(s.read(rival),original)
 def test_user_only_service(self):
  name=s.MANAGERS['strata'][4][0]
  original=s.ROOTS[1]/'dbus-1/services'/name
  s.write(s.DBUSDIR/name,s.read(original));s.write(original,None)
  s.change('flea');s.change('strata')
  self.assertIn('strata --gapplication-service',s.read(s.SERVICE))
  s.change();self.assertTrue((s.DBUSDIR/name).exists())
 def test_unknown_command_before_prompt(self):
  for path in (s.SERVICE,s.DBUSDIR/s.MANAGERS['strata'][4][0]):
   s.write(path,f'[D-BUS Service]\nName={s.BUS}\nExec=/usr/bin/other\n')
   with patch.object(s,'confirm') as prompt:
    with self.assertRaises(RuntimeError):s.change('flea')
    prompt.assert_not_called()
   s.write(path,None)
 def test_disabled(self):
  s.write(s.SHELL,'{"plugins":[]}');self.assertFalse(s.enabled())
  with self.assertRaises(RuntimeError):s.change('flea')
 def test_cancel(self):
  with patch.object(s,"confirm",return_value=False):
   s.change("folio")
  self.assertIsNone(s.get_state())
  self.assertIsNone(s.read(s.SERVICE))
 def test_tamper(self):
  s.change("flea")
  s.write(s.STATE/s.SAVED,s.read(s.STATE/s.SAVED).replace("flea","folio"))
  with self.assertRaises(RuntimeError):s.change()
 def test_fifo_and_symlink(self):
  path=s.DATA/"fifo"
  path.parent.mkdir(exist_ok=True)
  os.mkfifo(path)
  with self.assertRaises(RuntimeError):s.read(path)
  link=s.DATA/"link"
  link.symlink_to(s.CONFIG)
  with self.assertRaises(OSError):s.write(link/"other","test")
 def test_interrupted(self):
  old=s.read(s.MIMEFILE)
  s.write(s.STATE/"key",os.urandom(32).hex())
  s.save(s.JOURNAL,dict(before={str(s.MIMEFILE):old},expected={str(s.MIMEFILE):"new"},saved=None,before_modes=s.modes([str(s.MIMEFILE)]),expected_modes=s.modes([str(s.MIMEFILE)])))
  s.write(s.MIMEFILE,"new")
  s.recover()
  self.assertEqual(s.read(s.MIMEFILE),old)
 def test_edit_during_confirmation(self):
  def edit(msg):
   s.write(s.MIMEFILE,"external")
   return True
  with patch.object(s,"confirm",edit),self.assertRaises(RuntimeError):s.change("flea")
  self.assertEqual(s.read(s.MIMEFILE),"external")
 def test_native_collision(self):
  stock=s.DATA/"default/omarchy/omarchy-menu.jsonc"
  s.write(stock,'{"setup.default.files":{}}')
  with patch.dict(os.environ,OMARCHY_PATH=str(s.DATA)):
   s.register()
  self.assertIsNone(s.read(s.MENU))
 def test_modes(self):
  rival=s.DBUSDIR/"io.github.lgse.Strata.FileManager1.service"
  s.write(rival,"[D-BUS Service]\nName="+s.BUS+"\nExec=/usr/bin/strata --gapplication-service\n")
  for path in (rival,s.MIMEFILE,s.BINDINGS,s.PORTAL):path.chmod(0o640)
  s.change("flea")
  self.assertEqual(s.permissions(s.MIMEFILE),0o640)
  s.change("folio")
  s.change()
  for path in (rival,s.MIMEFILE,s.BINDINGS,s.PORTAL):self.assertEqual(s.permissions(path),0o640)
 def test_unknown_service(self):
  rival=s.DBUSDIR/"personal.service"
  s.write(rival,"[D-BUS Service]\nName="+s.BUS+"\nExec=/usr/bin/other\n")
  with patch.object(s,"confirm") as ask,self.assertRaises(RuntimeError):s.change("flea")
  ask.assert_not_called()
  self.assertTrue(rival.exists())
 def test_mode_drift(self):
  s.change("flea")
  s.MIMEFILE.chmod(0o644)
  with self.assertRaises(RuntimeError):s.change()
  self.assertEqual(s.permissions(s.MIMEFILE),0o644)
 def cli(self,*args):
  with patch("sys.argv",["switcher",*args]):return s.main()
 def test_adopt_then_switch_restore(self):
  s.change("folio")
  previous=s.read(s.STATE/s.SAVED)
  edited=s.read(s.MIMEFILE).replace("folio.desktop","com.thisisgm.flea.desktop")
  s.write(s.MIMEFILE,edited)
  self.assertEqual(self.cli("can-restore"),1)
  self.assertEqual(self.cli("can-adopt"),0)
  with patch.object(s,"confirm",return_value=False):self.cli("adopt")
  self.assertEqual(s.read(s.STATE/s.SAVED),previous)
  self.cli("adopt")
  archives=list(s.STATE.glob("backup-*.json"))
  self.assertEqual(len(archives),1)
  self.assertEqual(s.read(archives[0]),previous)
  self.assertEqual(s.permissions(archives[0]),0o600)
  self.assertEqual(self.cli("can-adopt"),1)
  self.assertEqual(self.cli("can-restore"),0)
  s.change("strata");s.change()
  self.assertEqual(s.read(s.MIMEFILE),edited)
 def test_edit_while_adopting(self):
  s.change("folio");s.write(s.MIMEFILE,"external")
  def edit(msg):
   s.write(s.MIMEFILE,"other");return True
  with patch.object(s,"confirm",edit),self.assertRaises(RuntimeError):self.cli("adopt")
  self.assertEqual(s.read(s.MIMEFILE),"other")
  self.assertTrue(s.drift(s.get_state()))
 def test_user_service_after_adoption(self):
  name=s.MANAGERS["strata"][4][0]
  source=s.ROOTS[1]/"dbus-1/services"/name
  s.write(s.DBUSDIR/name,s.read(source));s.write(source,None)
  s.change("folio");s.write(s.MIMEFILE,s.read(s.MIMEFILE)+"# edit\n")
  self.cli("adopt");s.change("strata");s.change()
  self.assertTrue(s.available("strata"))
  s.change("strata")
 def test_service_availability(self):
  path=s.ROOTS[1]/"dbus-1/services"/s.MANAGERS["strata"][4][0]
  for invalid in [None,"[D-BUS Service]\\nExec=/untrusted"]:
   s.write(path,invalid)
   self.assertFalse(s.available("strata"))
   with self.assertRaisesRegex(RuntimeError,"No matching"):s.change("strata")
 def test_user_installed_flea(self):
  exe=s.DATA/'flea/versions/0.6.1/lib/flea/flea-filemanager1'
  s.write(exe,'#!/bin/sh\n')
  desktop=s.DATA/'applications'/s.MANAGERS['flea'][2]
  s.write(desktop,"[Desktop Entry]\nType=Application\nMimeType=inode/directory;\nExec="+str(exe.parents[2]/'bin/flea')+" --gui %f\n")
  name=s.MANAGERS['flea'][4][0]
  s.write(s.ROOTS[1]/'dbus-1/services'/name,None)
  s.write(s.DBUSDIR/name,f'[D-BUS Service]\nName={s.BUS}\nExec={exe}\n')
  self.assertTrue(s.available('flea'))
  self.assertIn(str(exe),s.activation('flea'))
  for bad in ('/usr/bin/flea-filemanager1','/usr/lib/flea/other'):
   s.write(s.DBUSDIR/name,f'[D-BUS Service]\nName={s.BUS}\nExec={bad}\n')
   self.assertFalse(s.available('flea'))

 def test_last_error(self):
  path=s.STATE/"last-error";s.write(path,"old")
  self.cli("available","folio")
  with patch.object(s,"confirm",return_value=False):self.cli("select","folio")
  self.assertEqual(s.read(path),"old")
  self.cli("select","folio")
  self.assertIsNone(s.read(path))
 def test_private_errors(self):
  self.assertNotIn("/private",s.error_message(RuntimeError("/private")))
  self.assertIn("Use current settings",s.error_message(RuntimeError("Configuration changed")))
 def test_remove_and_register(self):
  initial='{"custom":{"label":"keep"}}'
  s.write(s.MENU,initial);s.register();menu=s.read(s.MENU)
  with patch.object(s,"confirm",return_value=False):self.cli("unregister")
  self.assertEqual(s.read(s.MENU),menu)
  self.cli("unregister");self.cli("offer")
  self.assertEqual(s.read(s.MENU),initial)
  self.cli("register");self.assertEqual(s.read(s.MENU),menu)
 def test_upgrade(self):
  old=s.entries()
  for name in (".remove",".adopt",".empty",".doctor"):del old[s.PREFIX+name]
  for key in s.MANAGERS:del old[s.PREFIX+".partial-"+key]
  with patch.object(s,"entries",return_value=old):s.register()
  original=s.read(s.MENU)
  with patch.object(s,"confirm",return_value=False):self.cli("offer")
  self.assertEqual(s.read(s.MENU),original)
  self.cli("register");self.assertIn(s.PREFIX+".remove",s.parse_jsonc(s.read(s.MENU)))
 def standalone(self,canonical=False):
  root=s.DATA/"flea"
  version=root/"versions/0.6.1"
  helper=version/"lib/flea/flea-filemanager1"
  app=version/"bin/flea"
  for exe in (app,helper):
   s.write(exe,"#!/bin/sh\n");exe.chmod(0o755)
  (root/"current").symlink_to("versions/0.6.1")
  self.launcher=s.DATA/"bin/flea"
  self.launcher.parent.mkdir()
  self.launcher.symlink_to(root/"current/bin/flea")
  s.write(s.DATA/"applications"/s.MANAGERS["flea"][2],
          f"[Desktop Entry]\nType=Application\nMimeType=inode/directory;\nExec={self.launcher} --gui %f\n")
  self.private=s.DBUSDIR/s.MANAGERS["flea"][4][0]
  self.helper=root/"current/lib/flea/flea-filemanager1"
  bus=s.BUS if canonical else "com.thisisgm.flea.FileManager1"
  s.write(s.SERVICE if canonical else self.private,f"[D-BUS Service]\nName={bus}\nExec={self.helper}\n")
 def test_private_before_default_and_restore(self):
  self.standalone()
  original=s.read(self.private)
  for key in ("flea","strata","flea"):
   s.change(key)
   if key=="flea":
    self.assertIn(str(self.helper),s.read(s.SERVICE))
    self.assertIn("Name="+s.BUS,s.read(s.SERVICE))
   self.assertEqual(s.read(self.private),original)
  s.change()
  self.assertIsNone(s.read(s.SERVICE))
  self.assertEqual(s.read(self.private),original)
 def test_only_canonical_after_switch(self):
  self.standalone(True)
  original=s.read(s.SERVICE)
  s.change("folio")
  self.assertTrue(s.available("flea"))
  s.change("flea")
  self.assertIn(str(self.helper),s.read(s.SERVICE))
  s.change()
  self.assertEqual(s.read(s.SERVICE),original)
 def test_no_mixing(self):
  self.standalone()
  s.write(self.private,None)
  self.assertTrue(s.detected("flea"))
  self.assertFalse(s.available("flea"))
  self.assertEqual(self.cli("partial","flea"),0)
  with patch.object(s,"confirm") as ask,self.assertRaises(RuntimeError):s.change("flea")
  ask.assert_not_called()
  self.assertIsNone(s.get_state())
 def test_bad_suffix_and_escape(self):
  self.standalone()
  fake=s.DATA/"wrong/lib/flea/flea-filemanager1"
  s.write(fake,"bad")
  self.helper.unlink();self.helper.symlink_to(fake)
  self.assertFalse(s.available("flea"))
  self.assertFalse(s.same_install("flea",str(fake),s.DATA/"wrong/bin/flea"))
 def test_diagnostics_private(self):
  self.standalone()
  self.assertIn("multiple",s.doctor())
  self.assertNotIn(str(s.DATA.parent),s.doctor())
 def test_symlinked_settings_switch(self):
  # Dotfiles setups symlink managed settings; switching follows the link and
  # keeps it, editing the real file the link points to.
  real=s.DATA/"dotfiles"/"bindings.lua"
  content=s.read(s.BINDINGS)
  s.write(real,content);s.BINDINGS.unlink();s.BINDINGS.symlink_to(real)
  s.change("folio")
  self.assertTrue(s.BINDINGS.is_symlink())
  self.assertEqual(s.read(s.BINDINGS),s.read(real))
  self.assertEqual(s.read(real).count(s.BSTART),1)
  self.assertIn("folio.desktop",s.read(s.MIMEFILE))
  s.change()
  self.assertTrue(s.BINDINGS.is_symlink())
  self.assertEqual(s.read(real),content)
 def test_broken_symlink_reports_missing(self):
  s.BINDINGS.unlink();s.BINDINGS.symlink_to(s.DATA/"dotfiles"/"bindings.lua")
  with self.assertRaisesRegex(RuntimeError,"Expected Omarchy Lua bindings"):s.change("folio")
  self.assertIsNone(s.get_state())
 def test_directory_symlink_still_refused(self):
  # parent() opens every path part with O_NOFOLLOW, so a symlinked directory
  # in the path stays refused even though a symlinked file is followed.
  link=s.DATA/"linked";link.parent.mkdir(exist_ok=True);link.symlink_to(s.CONFIG)
  with self.assertRaises(OSError):s.write(link/"other","test")
 def test_empty_menu(self):
  with patch.object(s,"ROOTS",[]),patch.object(s.shutil,"which",return_value=None):
   self.assertEqual(self.cli("empty"),0)
   self.assertEqual(s.doctor().count("not detected"),4)
 def test_unsupported_desktop(self):
  s.write(s.DATA/"applications"/"folio.desktop","[Desktop Entry]\nType=Application\nMimeType=inode/directory;\nExec=/bin/other\n")
  self.assertTrue(s.detected("folio"))
  self.assertFalse(s.available("folio"))
 def test_portal_pairing(self):
  self.standalone()
  bus="org.freedesktop.impl.portal.desktop.flea"
  s.write(s.DATA/"xdg-desktop-portal/portals/flea.portal",f"[portal]\nDBusName={bus}\nInterfaces={s.PICKER};\n")
  path=s.DBUSDIR/(bus+".service")
  s.write(path,f"[D-BUS Service]\nName={bus}\nExec=/usr/lib/flea/flea-portal\n")
  self.assertEqual(s.portal_backend("flea"),"gtk")
  s.write(path,f"[D-BUS Service]\nName={bus}\nExec={self.helper.with_name('flea-portal')}\n")
  self.assertEqual(s.portal_backend("flea"),"flea;gtk")
 def test_upgrade_011(self):
  old={k:v for k,v in s.entries().items() if ".partial-" not in k and not k.endswith((".empty",".doctor"))}
  with patch.object(s,"entries",return_value=old):s.register()
  self.cli("offer")
  self.assertIn(s.PREFIX+".doctor",s.parse_jsonc(s.read(s.MENU)))
 def test_private_service_requires_exact_name_and_flags(self):
  self.standalone()
  original=s.read(self.private)
  for raw in (original.replace("com.thisisgm.flea.FileManager1","org.example.Other"),
              original.rstrip()+" --gui\n"):
   s.write(self.private,raw)
   self.assertFalse(s.available("flea"))
   self.assertIsNone(s.read(s.SERVICE))
 def test_private_name_in_canonical_is_not_a_source(self):
  self.standalone()
  s.write(s.SERVICE,s.read(self.private));s.write(self.private,None)
  self.assertFalse(s.available("flea"))
 def test_broken_portal_uses_gtk(self):
  self.standalone()
  s.write(s.DATA/"xdg-desktop-portal/portals/flea.portal","[broken")
  self.assertEqual(s.portal_backend("flea"),"gtk")
 def test_check_does_not_execute_desktop_arguments(self):
  self.standalone()
  file=s.DATA/"applications"/s.MANAGERS["flea"][2]
  s.write(file,s.read(file).replace("Exec=","Exec=sh -c "))
  with patch.object(s.subprocess,"run") as process:
   self.assertFalse(s.available("flea"))
   s.doctor()
   process.assert_not_called()
 def test_bad_desktop_does_not_hide_other_apps(self):
  s.write(s.DATA/"applications"/"folio.desktop","[Desktop Entry]\nType=Application\nMimeType=inode/directory;\nExec=\"\n")
  self.assertFalse(s.available("folio"))
  self.assertTrue(s.available("strata"))
  self.assertIn("Strata:",s.doctor())
 def test_old_decline_replaced_once(self):
  s.write(s.STATE/"declined","1")
  with patch.object(s,"confirm",return_value=False) as ask:
   self.cli("offer");self.cli("offer")
   ask.assert_called_once()
  self.assertEqual(s.read(s.STATE/"declined"),s.installation_id())
 def test_reinstall_after_remove(self):
  folder=s.DATA/"plugin";folder.mkdir(parents=True)
  with patch.object(s,"SCRIPT",folder/"switcher.py"):
   self.cli("register");self.cli("unregister")
   with patch.object(s,"confirm",return_value=True) as ask:
    self.cli("offer");ask.assert_not_called()
    folder.rename(s.DATA/"backup");folder.mkdir()
    self.cli("offer");self.cli("offer")
    ask.assert_called_once()
    self.assertIsNone(s.read(s.STATE/"declined"))
    self.assertIn(s.PREFIX,s.parse_jsonc(s.read(s.MENU)))
 def test_reinstall_after_decline(self):
  with patch.object(s,"installation_id",return_value="first"),patch.object(s,"confirm",return_value=False):
   self.cli("offer")
  with patch.object(s,"installation_id",return_value="second"):
   self.cli("offer")
  self.assertIn(s.PREFIX,s.parse_jsonc(s.read(s.MENU)))
 def test_activation_waits_for_config(self):
  with patch.object(s,"enabled",side_effect=[False,True,True,True]),patch.object(s.time,"sleep") as pause:
   self.cli("offer")
   pause.assert_any_call(0.1)
  self.assertIn(s.PREFIX,s.parse_jsonc(s.read(s.MENU)))
 def redirect(self,path,name):
  target=s.HOME/"my dotfiles"/name
  target.parent.mkdir(exist_ok=True)
  path.rename(target)
  path.symlink_to(os.path.relpath(target,path.parent))
  return target
 def test_relative_renamed_targets(self):
  original={}
  for i,path in enumerate(s.settings()):
   target=self.redirect(path,f"custom {i}")
   target.chmod(0o640)
   original[path]=(path.readlink(),path.read_bytes())
   s.write(target.with_name(path.name),"keep")
  s.change("strata");s.change("flea")
  self.assertIn(s.BSTART,s.BINDINGS.read_text())
  self.assertIn("flea.desktop",s.MIMEFILE.read_text())
  self.assertIn("FileChooser",s.PORTAL.read_text())
  s.change()
  for path,(link,content) in original.items():
   self.assertEqual((path.readlink(),path.read_bytes()),(link,content))
   self.assertEqual(path.stat().st_mode & 0o777,0o640)
   self.assertEqual(path.resolve().with_name(path.name).read_text(),"keep")
 def repoint(self,path):
  other=path.resolve().with_name("other")
  other.write_bytes(path.read_bytes());other.chmod(path.stat().st_mode&0o777)
  path.unlink();path.symlink_to(other)
  return other
 def test_same_content_retarget_before_restore(self):
  target=self.redirect(s.BINDINGS,"original")
  s.change("folio")
  content=target.read_bytes()
  other=self.repoint(s.BINDINGS)
  self.assertEqual(self.cli("can-restore"),1)
  with self.assertRaisesRegex(RuntimeError,"Configuration changed"):s.change()
  self.assertEqual(other.read_bytes(),content)
  s.BINDINGS.unlink();s.BINDINGS.symlink_to(target)
  s.change()
  self.assertNotIn(s.BSTART,target.read_text())
  self.assertEqual(other.read_bytes(),content)
 def test_retarget_during_confirm(self):
  self.redirect(s.MIMEFILE,"mime")
  with patch.object(s,"confirm",side_effect=lambda msg:self.repoint(s.MIMEFILE)):
   with self.assertRaisesRegex(RuntimeError,"link changed"):s.change("flea")
  self.assertIsNone(s.get_state())
  self.assertIsNone(s.read(s.SERVICE))
 def test_retarget_interrupted_write(self):
  target=self.redirect(s.BINDINGS,"original")
  before=target.read_text()
  with patch.object(s,"query",side_effect=lambda:self.repoint(s.BINDINGS)):
   with self.assertRaisesRegex(RuntimeError,"link changed"):s.change("flea")
  self.assertIsNotNone(s.load(s.JOURNAL))
  with self.assertRaisesRegex(RuntimeError,"link changed"):s.recover()
  other=s.BINDINGS.resolve()
  s.BINDINGS.unlink();s.BINDINGS.symlink_to(target)
  s.recover()
  self.assertEqual(target.read_text(),before)
  self.assertIn(s.BSTART,other.read_text())
 def test_private_and_service_links(self):
  target=s.HOME/"file";target.write_text("unchanged")
  for path in (s.MENU,s.SERVICE,s.STATE/"key",s.STATE/s.JOURNAL,s.STATE/"last-error"):
   path.parent.mkdir(parents=True,exist_ok=True)
   path.symlink_to(target)
   with self.assertRaises(OSError):s.read(path)
   with self.assertRaises(OSError):s.write(path,"new")
   self.assertEqual(target.read_text(),"unchanged")
 def test_broken_links_do_not_create(self):
  for path in (s.MIMEFILE,s.PORTAL):
   path.unlink();path.symlink_to(s.HOME/"missing")
   with self.assertRaisesRegex(RuntimeError,"Broken"):s.change("strata")
   self.assertFalse((s.HOME/"missing").exists())
   path.unlink()
 def test_protected_targets(self):
  s.BINDINGS.unlink()
  for target in (Path("/etc/hosts"),s.MIMEFILE,s.STATE/"key",s.SERVICE):
   s.BINDINGS.symlink_to(target)
   with self.assertRaisesRegex(RuntimeError,"Unsupported link"):s.change("folio")
   s.BINDINGS.unlink()
 def test_nested_links(self):
  target=self.redirect(s.BINDINGS,"original")
  alias=s.HOME/"alias";alias.symlink_to(target.parent)
  s.BINDINGS.unlink();s.BINDINGS.symlink_to(alias/target.name)
  with self.assertRaisesRegex(RuntimeError,"Unsupported link"):s.change("folio")
 def test_duplicate_link_destination(self):
  target=self.redirect(s.BINDINGS,"original")
  s.PORTAL.unlink();s.PORTAL.symlink_to(target)
  with self.assertRaisesRegex(RuntimeError,"Duplicate"):s.change("folio")
 def test_old_state_does_not_authorize_link(self):
  s.change("folio")
  saved=s.get_state();saved.pop("links");s.save(s.SAVED,saved)
  self.assertFalse(s.drift(saved))
  self.redirect(s.BINDINGS,"original")
  self.assertTrue(s.drift(saved))
if __name__=='__main__':unittest.main()
