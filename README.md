# Taskbar Media Player

Um mini player que fica dentro da barra de tarefas do Windows 11 com a aparência de um botão nativo: fundo transparente, realce só ao passar o mouse e o mesmo tracinho que a barra mostra embaixo dos programas abertos. Mostra a capa, a música e os botões de voltar, tocar e avançar.

O tracinho cresce um pouco com o som enquanto a música toca. As cores seguem o tema (claro ou escuro) e a cor de destaque do Windows. Quando falta espaço, o player encolhe até ficar só a capa.

Funciona com o YouTube Music e com outros programas que aparecem nos controles de mídia do Windows.

## Como usar

Precisa de Windows 11 e Python 3.10 ou mais novo.

```bat
git clone https://github.com/matheusvicente-dev/taskbar-media-player
cd taskbar-media-player
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\pythonw launcher.py
```

O `requirements.txt` instala tudo o que o player usa, incluindo o `comtypes`.

Depois da primeira vez, o player sempre inicia com o Windows. Se você escolher "Fechar", ele sai da barra, mas o ícone continua na bandeja, nos ícones ocultos: clique nele para trazer o player de volta. Ele também volta quando o YouTube Music abrir. Para encerrar e tirar o ícone, feche o player e escolha "Sair" no menu do ícone.

Clique com o botão direito no player para mudar o lado, a largura e as outras opções. As preferências ficam em `settings.json`, criado na própria pasta.

## Arquivos

- `launcher.py`: inicia o player com o Windows, depois de uma falha e quando o YouTube Music abre
- `main.py`: o player, o menu e o painel de ajustes
- `taskbar_host.py`: encaixa o player dentro da barra e desvia dos ícones
- `win_taskbar.py`: encontra a barra de tarefas e abre o YouTube Music
- `media_controller.py`: lê a mídia que está tocando no Windows
- `audio_pulse.py`: mede o som do computador para a animação
- `config.py`: preferências, tema do Windows e início com o Windows
- `tests/`: testes, rodados com `.venv\Scripts\python.exe -m unittest discover -s tests`
