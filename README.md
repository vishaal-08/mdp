# MDP wearable stress monitoring

## Windows quick start

Open PowerShell inside a new folder and run this one line:

```powershell
Invoke-WebRequest -UseBasicParsing 'https://raw.githubusercontent.com/vishaal-08/mdp/main/scripts/windows/install.ps1' -OutFile .\Install-MDP.ps1 -ErrorAction Stop; powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\Install-MDP.ps1
```

Setup downloads the code, installs the Python environments, and starts the stack. For later runs, open `Start-MDP.cmd` for live monitoring or `Start-MDP-Demo.cmd` for synthetic data with the real ML model. Both open PowerShell with labeled service logs.

To add these shortcuts to an existing installation, open PowerShell next to `Start-MDP.cmd` and run:

```powershell
irm 'https://raw.githubusercontent.com/vishaal-08/mdp/main/scripts/windows/update.ps1' | iex
```

[Windows setup details](backend/README.md#windows-one-command-setup)

- [Architecture and ASCII data flow](architecture.md)
- [Backend, ML, and dashboard setup](backend/README.md)
- [ESP32 upload contract](ESP_GUY.md)
- [Agent setup and ownership](AGENTS.md)
