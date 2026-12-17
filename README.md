# Taskbar Media Player

Um mini player em forma de pílula que fica encaixado na barra de tarefas do Windows. Mostra a capa e a música que está tocando, usa as cores da capa e acompanha o som com uma animação.

Funciona com o YouTube Music e com outros programas que aparecem nos controles de mídia do Windows.

## Como usar

Precisa de Windows 11 e Python 3.10 ou mais novo.

```bat
git clone https://github.com/matheusvicente-dev/taskbar-media-player
cd taskbar-media-player
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\pythonw main.py
```

As preferências ficam em `settings.json`, criado na própria pasta.

## Arquivos

- `main.py`: a pílula, o menu e o painel de ajustes
- `media_controller.py`: lê a mídia que está tocando no Windows
- `audio_pulse.py`: mede o som do computador para a animação
- `theme_engine.py`: tira a paleta de cores da capa
- `win_taskbar.py`: encontra a barra de tarefas e o espaço livre nela
- `config.py`: preferências e início com o Windows
