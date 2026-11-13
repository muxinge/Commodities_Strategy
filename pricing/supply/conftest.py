import sys
from pathlib import Path

# pricing/supply itself, so sibling modules (fetch, forecast) import bare.
sys.path.insert(0, str(Path(__file__).parent))
# pricing/ (one level up), so `import contract` resolves pricing/contract.py
# -- the shared output contract every component's forecast.py builds on.
sys.path.insert(0, str(Path(__file__).parent.parent))


def pytest_configure(config):
    config.addinivalue_line(
        "markers", "slow: downloads STEO archives over the network (cached after first run)"
    )
