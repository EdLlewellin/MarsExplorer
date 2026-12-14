"""Native bundle entry point. No checkout or external Python installation required."""
import multiprocessing
import os
from pathlib import Path
import sys

if __name__ == '__main__':
    multiprocessing.freeze_support()
    import certifi
    os.environ.setdefault('SSL_CERT_FILE', certifi.where())
    os.environ.setdefault('CURL_CA_BUNDLE', certifi.where())
    if sys.platform == 'win32':
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID('EdLlewellin.MarsExplorer')
    if sys.argv[1:] in (['--self-test'], ['--self-test-online']):
        import traceback
        with Path('smoke.txt').open('x', encoding='utf8') as output:
            try:
                from smoke import verify
                verify(output, sys.argv[1].endswith('online'))
            except Exception:
                traceback.print_exc(file=output)
                sys.exit(1)
    else:
        from marsexplorer.gui.main_window import main
        main()
