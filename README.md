# Element-Tester
This will be a program for the Frymaster Element Tester to test the high potential and resistance.

## Important Testing Information
- This version of the Element Tester uses the Fluke287 so all the measurement logic is internal unlike Version 1 of the Element Tester
- This version also has the option to switch between the USB-ERB08 relay module or the USB-PDIS08 relay module for better interchangability

## Instrument Information
- FLUKE287 DMM = COM11
- ERB08\PDIS08(Left Pin) = Board 0 in Instacal
- ERB08\PDIS08(Right Pin) = Board 1 in Instacal
- AR3865 = COM6

## Installing and deploying this program
- Install python version 3.13
- Go to this location (L:\Test Engineering\Tester Information\ElementTesterV3(Python)) and move the files in the dist folder (under the proper Element Tester version) into the main folder
  - The folder structure on the local machine should be
    - ElementTesterV3
      - main (folder)
      - backup (folder)
      - data (folder)
- Make sure anything involving a com port is configured correctly
  - Hypot3865 = COM 6
  - Fluke287 = COM 11

## If you are trying to change anything involving the range for a specific element
- Step 1: Navigate to the configuration_ui.py file in the "src\element_tester\system\ui" folder
- Step 2: From lines 149 to 163 it has the element configuration settings and lines 155-163 are the resistance ranges that go with specific element configurations
- Step 3: Change or add the resistance range you need and then proceed to the next section to build the application and deploy it

## If you are trying to rebuild a new executable file (.exe file) after changing something in the code use this process
- Step 1: cd into this file location in VSCode "L:\Test Engineering\Tester Information\ElementTester\ElementTesterV3"
- Step 2: After making whatever changes you need to make, go into the virtual environment with this sequence of strings in the terminal
  - Prompt 1: set-executionpolicy -scope process -executionpolicy bypass
  - Prompt 2: .\.venv\scripts\activate.ps1
- Step 3: Then you'll run the file that builds and backs up the program all in one which is "python build_application.py"
- Step 4: After it finishes building it'll prompt you to add a update log message and then its built
- Step 5: Simply deploy it on the tester in the plant by going into this folder, "L:\Test Engineering\Tester Information\ElementTester\ElementTesterV3\build\ElementTesterV3"
          and copying everything and then pasting everything into the "C:\Files\ElementTester\ElementTesterV3\main" folder


  
