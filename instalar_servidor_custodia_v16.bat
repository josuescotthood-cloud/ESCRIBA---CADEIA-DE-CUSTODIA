@echo off
chcp 65001 >nul
title Instalador Automatico v15 - Controle de Custodia Digital (FAV) PCRS

set "ORIGEM=%~dp0"
if "%ORIGEM:~-1%"=="\" set "ORIGEM=%ORIGEM:~0,-1%"
set "DESTINO=C:\Sistema_Custodia_PCRS"
set "PORTA=8083"

echo ============================================================================
echo   INSTALADOR AUTOMATICO v15 - CONTROLE DE CUSTODIA DIGITAL (FAV) - PCRS
echo ============================================================================
echo   Pasta de origem : %ORIGEM%
echo   Pasta destino   : %DESTINO%
echo ============================================================================
echo.

REM 1. Localizar pythonw.exe real nas pastas padrao do Windows
set "PYTHONW_EXE="
for %%P in (
    "%LocalAppData%\Programs\Python\Python313\pythonw.exe"
    "%LocalAppData%\Programs\Python\Python312\pythonw.exe"
    "%LocalAppData%\Programs\Python\Python311\pythonw.exe"
    "%LocalAppData%\Programs\Python\Python310\pythonw.exe"
    "C:\Program Files\Python313\pythonw.exe"
    "C:\Program Files\Python312\pythonw.exe"
    "C:\Program Files\Python311\pythonw.exe"
    "C:\Python313\pythonw.exe"
    "C:\Python312\pythonw.exe"
) do (
    if not defined PYTHONW_EXE if exist %%P set "PYTHONW_EXE=%%~P"
)

if not defined PYTHONW_EXE (
    for /f "delims=" %%i in ('where pythonw 2^>nul') do (
        if not defined PYTHONW_EXE for %%A in ("%%i") do if %%~zA GTR 1000 set "PYTHONW_EXE=%%i"
    )
)

if not defined PYTHONW_EXE (
    echo [AVISO] Python 3 nao encontrado. Tentando instalar via winget...
    where winget >nul 2>&1
    if %errorlevel%==0 (
        winget install -e --id Python.Python.3.12 --silent --accept-package-agreements --accept-source-agreements
        for %%P in (
            "%LocalAppData%\Programs\Python\Python312\pythonw.exe"
            "C:\Program Files\Python312\pythonw.exe"
        ) do (
            if not defined PYTHONW_EXE if exist %%P set "PYTHONW_EXE=%%~P"
        )
    )
)

if not defined PYTHONW_EXE (
    echo.
    echo [ERRO] Python 3 nao encontrado neste computador!
    echo Baixe o Python 3 em: https://www.python.org/downloads/windows/
    echo Marque a opcao "Add Python to PATH" durante a instalacao e rode novamente.
    echo.
    pause
    exit /b 1
)

set "PYTHON_EXE=%PYTHONW_EXE:pythonw.exe=python.exe%"
echo [OK] Python silencioso encontrado: "%PYTHONW_EXE%"
echo.

REM 2. Encerrar servidor anterior (se houver) antes de atualizar arquivos
echo [1/7] Verificando se ha servidor anterior em execucao...
powershell -NoProfile -ExecutionPolicy Bypass -Command "Get-CimInstance Win32_Process -Filter \"Name='pythonw.exe' OR Name='python.exe' OR Name='pyw.exe'\" | Where-Object { $_.CommandLine -like '*servidor_custodia*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }" >nul 2>&1

REM 3. Criar pasta fixa de instalacao e copiar arquivos
echo [2/7] Copiando arquivos para "%DESTINO%"...
if not exist "%DESTINO%" mkdir "%DESTINO%"

for %%F in ("%ORIGEM%\painel_custodia*.html" "%ORIGEM%\index.html" "%ORIGEM%\servidor_custodia*.pyw" "%ORIGEM%\versao.json" "%ORIGEM%\manifest.json" "%ORIGEM%\sw.js" "%ORIGEM%\icon-*.png") do (
    if exist "%%~F" copy /Y "%%~F" "%DESTINO%\" >nul
)

for %%D in ("controle_custodia_pcrs.db" "controle_custodia_dpsjn.db") do (
    if exist "%ORIGEM%\%%~D" (
        if not exist "%DESTINO%\%%~D" copy /Y "%ORIGEM%\%%~D" "%DESTINO%\" >nul
    )
)

set "SERVIDOR_PYW="
for %%V in (v16 v15 v14 v13 v12 v11 v10 v9 v8 v7 v6 v5) do (
    if not defined SERVIDOR_PYW if exist "%DESTINO%\servidor_custodia_%%V.pyw" set "SERVIDOR_PYW=%DESTINO%\servidor_custodia_%%V.pyw"
)
if not defined SERVIDOR_PYW if exist "%DESTINO%\servidor_custodia.pyw" set "SERVIDOR_PYW=%DESTINO%\servidor_custodia.pyw"

if not defined SERVIDOR_PYW (
    echo [ERRO] Nenhum arquivo servidor_custodia*.pyw encontrado em "%ORIGEM%"!
    echo Certifique-se de que servidor_custodia_v15.pyw e painel_custodia_v15.html estao na mesma pasta deste .bat.
    pause
    exit /b 1
)
echo     [OK] Servidor selecionado: "%SERVIDOR_PYW%"

REM 4. Converter icon-192.png em custodia.ico para o atalho da Area de Trabalho ter icone proprio do App
echo [3/7] Gerando icone exclusivo do aplicativo (custodia.ico)...
powershell -NoProfile -ExecutionPolicy Bypass -Command "if (Test-Path '%DESTINO%\icon-192.png') { Add-Type -AssemblyName System.Drawing; $pngBytes = [System.IO.File]::ReadAllBytes('%DESTINO%\icon-192.png'); $ms = New-Object System.IO.MemoryStream; $bw = New-Object System.IO.BinaryWriter($ms); $bw.Write([uint16]0); $bw.Write([uint16]1); $bw.Write([uint16]1); $bw.Write([byte]192); $bw.Write([byte]192); $bw.Write([byte]0); $bw.Write([byte]0); $bw.Write([uint16]1); $bw.Write([uint16]32); $bw.Write([uint32]$pngBytes.Length); $bw.Write([uint32]22); $bw.Write($pngBytes); [System.IO.File]::WriteAllBytes('%DESTINO%\custodia.ico', $ms.ToArray()); $bw.Dispose(); $ms.Dispose() }" >nul 2>&1

REM 5. Configurar inicializacao automatica ao ligar o Windows (pythonw.exe sem tela preta)
echo [4/7] Configurando inicializacao automatica ao ligar o PC...
set "STARTUP_DIR=%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup"
powershell -NoProfile -ExecutionPolicy Bypass -Command "$ws = New-Object -ComObject WScript.Shell; $s = $ws.CreateShortcut('%STARTUP_DIR%\Servidor_Custodia_PCRS.lnk'); $s.TargetPath = '%PYTHONW_EXE%'; $s.Arguments = '\"%SERVIDOR_PYW%\"'; $s.WorkingDirectory = '%DESTINO%'; $s.Save()" >nul 2>&1

REM 6. Criar atalhos na Area de Trabalho real (modo App em janela propria + icone da Custodia)
echo [5/7] Criando atalhos na Area de Trabalho...
powershell -NoProfile -ExecutionPolicy Bypass -Command "$desk = [Environment]::GetFolderPath('Desktop'); $ws = New-Object -ComObject WScript.Shell; $edge = @('C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe','C:\Program Files\Microsoft\Edge\Application\msedge.exe') | Where-Object { Test-Path $_ } | Select-Object -First 1; $chrome = @('C:\Program Files\Google\Chrome\Application\chrome.exe','C:\Program Files (x86)\Google\Chrome\Application\chrome.exe') | Where-Object { Test-Path $_ } | Select-Object -First 1; $nav = if ($edge) { $edge } elseif ($chrome) { $chrome } else { $null }; if ($nav) { $s = $ws.CreateShortcut((Join-Path $desk 'Controle de Custodia (FAV).lnk')); $s.TargetPath = $nav; $s.Arguments = '--app=http://localhost:%PORTA%/ --new-window --user-data-dir=\"%DESTINO%\AppPerfil\"'; $s.WorkingDirectory = '%DESTINO%'; if (Test-Path '%DESTINO%\custodia.ico') { $s.IconLocation = '%DESTINO%\custodia.ico,0' }; $s.Save() } else { '[InternetShortcut]`r`nURL=http://localhost:%PORTA%/' | Set-Content (Join-Path $desk 'Controle de Custodia (FAV).url') -Encoding ASCII }; $sp = $ws.CreateShortcut((Join-Path $desk 'Pasta Sistema Custodia.lnk')); $sp.TargetPath = '%DESTINO%'; $sp.Save()" >nul 2>&1

REM 7. Liberar porta 8083 no Firewall
echo [6/7] Configurando Firewall do Windows para a porta %PORTA%...
net session >nul 2>&1
if %errorlevel%==0 (
    netsh advfirewall firewall delete rule name="Servidor Custodia PCRS (%PORTA%)" >nul 2>&1
    netsh advfirewall firewall add rule name="Servidor Custodia PCRS (%PORTA%)" dir=in action=allow protocol=TCP localport=%PORTA% >nul 2>&1
    echo     [OK] Porta %PORTA% liberada no Firewall.
) else (
    echo     [AVISO] Execute como Administrador para liberar o Firewall automaticamente.
)

REM 8. Iniciar o servidor agora sem tela preta e validar porta 8083 + PID
echo [7/7] Iniciando servidor Python e testando porta %PORTA%...
start "" /D "%DESTINO%" "%PYTHONW_EXE%" "%SERVIDOR_PYW%"
timeout /t 2 /nobreak >nul

netstat -an | find ":%PORTA% " | find "LISTENING" >nul
if %errorlevel%==0 (
    echo     [OK] Servidor Python ATIVO e escutando na porta %PORTA%!
    for /f "usebackq delims=" %%P in (`powershell -NoProfile -Command "Get-CimInstance Win32_Process -Filter \"Name='pythonw.exe' OR Name='python.exe'\" | Where-Object { $_.CommandLine -like '*servidor_custodia*' } | Select-Object -ExpandProperty ProcessId"`) do (
        echo     [OK] Processo em segundo plano ativo: pythonw.exe ^(PID %%P^)
    )
    echo     OBS: No Gerenciador de Tarefas, ele fica em "Processos em segundo plano" ^(nao abre tela preta^).
) else (
    echo     [AVISO] Porta %PORTA% nao respondeu. Verificando erro do Python...
    "%PYTHON_EXE%" "%SERVIDOR_PYW%"
)

REM 9. Gerar Kit para PCs Clientes
set "IP_PRINCIPAL="
for /f "usebackq delims=" %%A in (`powershell -NoProfile -Command "Get-NetIPAddress -AddressFamily IPv4 | Where-Object { $_.IPAddress -notlike '127.*' -and $_.IPAddress -notlike '169.254.*' } | Select-Object -ExpandProperty IPAddress"`) do (
    if not defined IP_PRINCIPAL set "IP_PRINCIPAL=%%A"
)
if not defined IP_PRINCIPAL set "IP_PRINCIPAL=localhost"

set "KIT_DIR=%DESTINO%\PC_Cliente"
if not exist "%KIT_DIR%" mkdir "%KIT_DIR%"
if exist "%DESTINO%\custodia.ico" copy /Y "%DESTINO%\custodia.ico" "%KIT_DIR%\custodia.ico" >nul
(
    echo [InternetShortcut]
    echo URL=http://%IP_PRINCIPAL%:%PORTA%/
) > "%KIT_DIR%\Abrir_Custodia_FAV.url"

(
    echo @echo off
    echo title Criar Atalho App - Controle de Custodia ^(FAV^)
    echo set "ICO_SRC=%%~dp0custodia.ico"
    echo if not exist "%%LocalAppData%%\Sistema_Custodia_Cliente" mkdir "%%LocalAppData%%\Sistema_Custodia_Cliente"
    echo if exist "%%ICO_SRC%%" copy /Y "%%ICO_SRC%%" "%%LocalAppData%%\Sistema_Custodia_Cliente\custodia.ico" ^>nul
    echo powershell -NoProfile -Command "$desk = [Environment]::GetFolderPath('Desktop'); $ws = New-Object -ComObject WScript.Shell; $edge = @('C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe','C:\Program Files\Microsoft\Edge\Application\msedge.exe') | Where-Object { Test-Path $_ } | Select-Object -First 1; $chrome = @('C:\Program Files\Google\Chrome\Application\chrome.exe','C:\Program Files (x86)\Google\Chrome\Application\chrome.exe') | Where-Object { Test-Path $_ } | Select-Object -First 1; $nav = if ($edge) { $edge } elseif ($chrome) { $chrome } else { $null }; $ico = Join-Path $env:LocalAppData 'Sistema_Custodia_Cliente\custodia.ico'; if ($nav) { $s = $ws.CreateShortcut((Join-Path $desk 'Controle de Custodia (FAV).lnk')); $s.TargetPath = $nav; $s.Arguments = '--app=http://%IP_PRINCIPAL%:%PORTA%/ --new-window --user-data-dir=\"' + $env:LocalAppData + '\Sistema_Custodia_Cliente\AppPerfil\"'; if (Test-Path $ico) { $s.IconLocation = $ico + ',0' }; $s.Save() } else { '[InternetShortcut]`r`nURL=http://%IP_PRINCIPAL%:%PORTA%/' | Set-Content (Join-Path $desk 'Controle de Custodia (FAV).url') -Encoding ASCII }"
    echo echo Atalho em modo App criado na Area de Trabalho apontando para http://%IP_PRINCIPAL%:%PORTA%/
    echo pause
) > "%KIT_DIR%\Instalar_Atalho_Cliente.bat"

echo.
echo ============================================================================
echo   INSTALACAO CONCLUIDA!
echo ============================================================================
echo   Pasta instalada : %DESTINO%
echo   Atalhos criados : Controle de Custodia (FAV) [Modo App] + Pasta Sistema Custodia
echo   Acesso local    : http://localhost:%PORTA%/
echo   Acesso rede     : http://%IP_PRINCIPAL%:%PORTA%/
echo   Kit PC Cliente  : %KIT_DIR%
echo ============================================================================
echo.
pause
