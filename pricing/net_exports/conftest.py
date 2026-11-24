import sys
from pathlib import Path

# this component's own src/, so sibling modules import bare
sys.path.insert(0, str(Path(__file__).parent / "src"))
# pricing/, so `import contract` resolves the shared output contract
sys.path.insert(0, str(Path(__file__).parent.parent))


def pytest_configure(config):
    config.addinivalue_line(
        "markers", "network: touches a live pipeline bulletin board"
    )
