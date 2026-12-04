# Jetson hardware tests for RHEL

Run the pytest suite from a workstation against a dedicated NVIDIA Jetson running RHEL and JetPack. Tests use SSH, and some install packages, change device settings, suspend the board, or reboot it. Configure the target’s trusted package repositories, including any EPEL packages needed by the selected tests, before running the suite.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt

export JETSON_HOST=jetson.example.org
export JETSON_USERNAME=root
export JETSON_KEY_PATH="$HOME/.ssh/id_ed25519"
python -m pytest tests_suites/cuda/ -v
```

For password authentication, supply `JETSON_PASSWORD` through the environment. To run the full suite, use `python -m pytest tests_suites/`. Diagnostic logs and reports are written locally. See the [suite guide](tests_suites/README.md) for hardware coverage, image selection, and pytest options.
