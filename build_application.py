import subprocess
import sys
import shutil
import re
import time
from pathlib import Path


def build_element_tester():
    """
    Builds the Element Tester application using PyInstaller with predefined arguments.
    """
    project_root = Path(__file__).resolve().parent
    script_path = project_root / "src" / "element_tester" / "system" / "core" / "test_runner.py"
    if not script_path.exists():
        print(f"Error: {script_path} does not exist.")
        sys.exit(1)

    # ==================================================================
    # === Backup Previous Build (build_backups/Version###) ==============
    # Purpose: copy the existing `build/ElementTesterV3` folder into a
    # versioned directory under `build_backups` so old builds are retained.
    # NOTE: the backups live outside the mutable `build/` workspace so they
    # are not removed when the build folder is cleaned.
    # ==================================================================
    backup_root = project_root / "build_backups"
    backup_root.mkdir(parents=True, exist_ok=True)
    existing_versions = []
    for p in backup_root.iterdir():
        if p.is_dir():
            m = re.match(r"Version(\d+)$", p.name)
            if m:
                existing_versions.append(int(m.group(1)))
    next_num = max(existing_versions) + 1 if existing_versions else 1
    new_version_name = f"Version{next_num:03d}"
    new_version_folder = backup_root / new_version_name
    old_build_folder = project_root / "build" / "ElementTesterV3"
    data_folder = project_root / "data"
    
    if old_build_folder.exists():
        print(f"Backing up previous build to {new_version_folder}")
        try:
            # Copy the executable and dependencies
            shutil.copytree(old_build_folder, new_version_folder)
            
            # Also copy the data folder for complete self-containment
            backup_data_folder = new_version_folder / "data"
            if data_folder.exists():
                shutil.copytree(data_folder, backup_data_folder)
                print(f"Included data folder in backup: {backup_data_folder}")
            else:
                print(f"Warning: Data folder not found for backup: {data_folder}")
                
        except shutil.Error as e:
            print(f"Warning: Could not backup previous build due to permission errors: {e}")
            print("Continuing without backup...")
            # Create empty backup folder anyway
            new_version_folder.mkdir(exist_ok=True)
    else:
        print(f"No previous build found; creating empty backup folder {new_version_folder}")
        new_version_folder.mkdir()

    # ==================================================================
    # === Update Notes Placement =======================================
    # Notes for the *new* build are collected after PyInstaller finishes
    # and are written into `build/ElementTesterV3/update_log.txt`. On the
    # next run that file will be copied into the next `build_backups/Version###`.
    # ==================================================================

    # ==================================================================
    # === Clean Build Workspace =======================================
    # Purpose: remove any previous `build/` or legacy `dist/` directories
    # so PyInstaller starts with a fresh workspace and predictable output.
    # ==================================================================
    def remove_folder_with_retry(folder_path, max_retries=10, delay=3):
        """Remove a folder with retries to handle Windows file locking issues."""
        for attempt in range(max_retries):
            try:
                if folder_path.exists():
                    shutil.rmtree(folder_path)
                return True
            except OSError as e:
                if attempt < max_retries - 1:
                    print(f"Failed to remove {folder_path} (attempt {attempt + 1}/{max_retries}): {e}")
                    time.sleep(delay)
                else:
                    print(f"Warning: Could not remove {folder_path} after {max_retries} attempts: {e}")
                    print("You may need to manually delete the folder or close any applications using it.")
                    return False
        return False

    build_folder = project_root / "build"
    if build_folder.exists():
        print(f"Removing old build folder: {build_folder}")
        if not remove_folder_with_retry(build_folder):
            print("Error: Could not remove old build folder. Please manually delete it or close any applications using it.")
            sys.exit(1)
    # older versions used a separate dist directory; remove it as well
    dist_folder = project_root / "dist"
    if dist_folder.exists():
        print(f"Removing old dist folder: {dist_folder}")
        if not remove_folder_with_retry(dist_folder):
            print("Error: Could not remove old dist folder. Please manually delete it or close any applications using it.")
            sys.exit(1)

    # ==================================================================
    # === PyInstaller Hidden Imports ==================================
    # List modules that PyInstaller may not discover automatically (dynamic
    # imports, optional platform modules, or packages providing DLLs). These
    # are passed to PyInstaller via `--hidden-import` so they are bundled.
    # ==================================================================
    hidden_imports = [
        # Hipot test modules
        "element_tester.programs.hipot_test",
        "element_tester.programs.hipot_test.test_1_hypot",
        # Measurement test modules
        "element_tester.programs.measurement_test",
        "element_tester.programs.measurement_test.test_1_leftpin1to6",
        "element_tester.programs.measurement_test.test_2_leftpin2to5",
        "element_tester.programs.measurement_test.test_3_leftpin3to4",
        "element_tester.programs.measurement_test.test_4_rightpin1to6",
        "element_tester.programs.measurement_test.test_5_rightpin2to5",
        "element_tester.programs.measurement_test.test_6_rightpin3to4",
        # Simulate test modules (if any)
        "element_tester.programs.simulate_test",
        # Printing support (pywin32)
        "win32print",
        "win32ui",
        "win32",
        "win32.lib",
        "element_tester.system.procedures.system_info",
        "element_tester.system.procedures.result_logging",
    ]

    build_folder = project_root / "build"
    
    # ==================================================================
    # === PyInstaller Arguments =======================================
    # Configure PyInstaller to produce an "onedir" bundle and place all
    # outputs under `build/`. `--workpath` (aka work/build artifacts)
    # is placed under `build/build_artifacts` and spec files are written
    # into `build/` as well.
    # ==================================================================
    pyinstaller_args = [
        "pyinstaller",
        "--clean",
        "--noconfirm",
        "--onedir",
        "--windowed",
        "--name", "ElementTesterV3",
        "--distpath", str(build_folder),
        # PyInstaller uses "--workpath" (or "-w") for the build directory
        "--workpath", str(build_folder / "build_artifacts"),
        "--specpath", str(build_folder),
    ]
    
    # ------------------------------------------------------------------
    # Add hidden imports to PyInstaller command
    # ------------------------------------------------------------------
    for hidden in hidden_imports:
        pyinstaller_args.extend(["--hidden-import", hidden])

    # ------------------------------------------------------------------
    # Ensure win32/pywin32 resources are bundled
    # The win32 package contains DLLs and data files PyInstaller may miss;
    # collect them explicitly so the frozen exe can print on machines without
    # internet access.
    # ------------------------------------------------------------------
    pyinstaller_args.extend(["--collect-all", "win32"])

    # Collect pywin32_system32 binaries (low-level DLLs used by pywin32)
    pyinstaller_args.extend(["--collect-binaries", "pywin32_system32"]) 

    # ------------------------------------------------------------------
    # Add data files to be bundled with the executable
    # Include the entire data/ folder so the app can read/write config and results
    # ------------------------------------------------------------------
    data_folder = project_root / "data"
    if data_folder.exists():
        pyinstaller_args.extend(["--add-data", f"{data_folder};data"])
        print(f"Including data folder: {data_folder}")
    else:
        print(f"Warning: Data folder not found at {data_folder}")

    pyinstaller_args.append(str(script_path))

    # ==================================================================
    # === Run PyInstaller ==============================================
    # This executes the assembled PyInstaller CLI. Output will be written to
    # `build/ElementTesterV3` (onedir bundle) and intermediate artifacts to
    # `build/build_artifacts`.
    # ==================================================================
    print("Running PyInstaller with arguments:")
    print(" ".join(pyinstaller_args))

    try:
        subprocess.run(pyinstaller_args, check=True)
        print("Build completed successfully.")
        # Prompt for update notes to attach to the newly created build directory.
        try:
            new_build_dir = build_folder / "ElementTesterV3"
            new_build_dir.mkdir(parents=True, exist_ok=True)
            update_log = new_build_dir / "update_log.txt"
            print("Enter update notes for the new build (leave blank to skip):")
            try:
                note = input().strip()
            except EOFError:
                note = ""
            if note:
                with open(update_log, "a", encoding="utf-8") as ul:
                    ul.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} - {note}\n")
        except Exception:
            # Non-interactive environments may fail input(); ignore silently
            pass
    except subprocess.CalledProcessError as e:
        print(f"Build failed with error: {e}")
        sys.exit(e.returncode)


if __name__ == "__main__":
    build_element_tester()
