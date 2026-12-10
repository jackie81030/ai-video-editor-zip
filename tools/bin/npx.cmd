@echo off
rem npx shim: 'npx hyperframes ...' runs the bundled HyperFrames instead of downloading it.
rem Anything else goes to the bundled Node's npx. Only works inside run.cmd's environment.
rem Arguments are passed on as the raw text (%*), never rebuilt with shift/%1:
rem %1 splits on commas, so "--at 1,2,3" used to arrive as three arguments (student reports 2026-12).
setlocal
if /i not "%~1"=="hyperframes" (
  call "%KIT%\tools\node\npx.cmd" %*
  exit /b
)
set "ARGS=%*"
node "%KIT%\tools\hyperframes\node_modules\hyperframes\bin\hyperframes.mjs" %ARGS:*hyperframes=%
exit /b %errorlevel%
