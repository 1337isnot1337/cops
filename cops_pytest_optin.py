"""Enable the optional pytest reporter in this interpreter only."""

import os


def pytest_configure(config):
    if os.environ.get('COPS_PYTEST') == '1':
        config.pluginmanager.import_plugin('cops_pytest_agent')
