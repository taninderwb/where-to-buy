"""Start an isolated test-IP demo alongside the normal localhost server."""
import os
import runpy

if __name__ == '__main__':
    os.environ['LOCATOR_TEST_IP'] = '207.35.133.98'
    os.environ['PORT'] = '8001'
    runpy.run_module('server', run_name='__main__')
