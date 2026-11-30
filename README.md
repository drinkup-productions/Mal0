# Mal0
Mal0 Project

## Linux quick start

```sh
./install.sh        # system packages, clone/update, venv + pip, npm bridge, omp binary
./start.sh          # launches the app (broker + GUI)
```

Agent backend: set up OMP with your preferred provider **first**, then use
`"backend": "omp"` in config.json — full guide in [README-OMP.md](README-OMP.md).
Per-aspect system requirements: [docs/REQUIREMENTS-LINUX.md](docs/REQUIREMENTS-LINUX.md).
