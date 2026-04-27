# -*- mode: python ; coding: utf-8 -*-
from PyInstaller.utils.hooks import collect_dynamic_libs
from PyInstaller.utils.hooks import collect_all
import os

# Include the data folder
data_folder = os.path.join(os.path.dirname(SPEC), '..', 'data')
if os.path.exists(data_folder):
    datas = [(data_folder, 'data')]
else:
    datas = []

binaries = []
hiddenimports = ['element_tester.programs.hipot_test', 'element_tester.programs.hipot_test.test_1_hypot', 'element_tester.programs.measurement_test', 'element_tester.programs.measurement_test.test_1_leftpin1to6', 'element_tester.programs.measurement_test.test_2_leftpin2to5', 'element_tester.programs.measurement_test.test_3_leftpin3to4', 'element_tester.programs.measurement_test.test_4_rightpin1to6', 'element_tester.programs.measurement_test.test_5_rightpin2to5', 'element_tester.programs.measurement_test.test_6_rightpin3to4', 'element_tester.programs.simulate_test', 'win32print', 'win32ui', 'win32', 'win32.lib', 'element_tester.system.procedures.system_info', 'element_tester.system.procedures.result_logging']
binaries += collect_dynamic_libs('pywin32_system32')
tmp_ret = collect_all('win32')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]


a = Analysis(
    ['\\\\fryfs001v\\eng\\DEPTS\\LAB\\Test Engineering\\Tester Information\\ElementTester\\ElementTesterV3\\src\\element_tester\\system\\core\\test_runner.py'],
    pathex=[],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='ElementTesterV3',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='ElementTesterV3',
)
