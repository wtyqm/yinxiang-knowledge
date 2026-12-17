$python=Join-Path $HOME '.cache/codex-runtimes/codex-primary-runtime/dependencies/python/python.exe'
& $python -I -X utf8 -c 'import sys,runpy;sys.path.insert(0,sys.argv.pop(1));runpy.run_module(''kb'',run_name=''__main__'')' $PSScriptRoot @args
exit $LASTEXITCODE
