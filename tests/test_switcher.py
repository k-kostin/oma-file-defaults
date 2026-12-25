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
  self.p=patch.multiple(s,CONFIG=c,DATA=d,STATE=state,ROOTS=[d,sysdata],MENU=c/'omarchy/extensions/omarchy-menu.jsonc',SHELL=c/'omarchy/shell.json',BINDINGS=c/'hypr/bindings.lua',PORTAL=c/'xdg-desktop-portal/hyprland-portals.conf',MIMEFILE=c/'mimeapps.list',DBUSDIR=d/'dbus-1/services',SERVICE=d/'dbus-1/services'/f'{s.BUS}.service')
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
  self.assertEqual(len([k for k in s.parse_jsonc(a) if k.startswith(s.PREFIX)]),8)
 def test_empty(self):
  base='{}';s.write(s.MENU,base);s.register();self.assertEqual(len(s.parse_jsonc(s.read(s.MENU))),8);self.assertEqual(s.remove_block(s.read(s.MENU),s.START,s.END),base)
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
  for name in (".remove",".adopt"):del old[s.PREFIX+name]
  with patch.object(s,"entries",return_value=old):s.register()
  original=s.read(s.MENU)
  with patch.object(s,"confirm",return_value=False):self.cli("offer")
  self.assertEqual(s.read(s.MENU),original)
  self.cli("register");self.assertIn(s.PREFIX+".remove",s.parse_jsonc(s.read(s.MENU)))
if __name__=='__main__':unittest.main()
