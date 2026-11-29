<#
Voix du bot sous Windows : démarre / arrête le serveur de voix (outils_pc/serveur_tts, dans WSL) et, si le bot est
sur une autre machine, le tunnel SSH qui lui permet de le joindre sur son propre 127.0.0.1:8179.

  voix_bot.ps1            démarre le serveur (et le tunnel si BOT_SSH est défini) ; le bot l'appelle sur TTS_URL
  voix_bot.ps1 -Arreter   arrête les deux (libère la mémoire de la carte graphique)
  voix_bot.ps1 -Etat      dit ce qui tourne
  voix_bot.ps1 -Test "phrase"   fait dire une phrase (WAV dans le dossier temporaire)

Réglages (variables d'environnement) :
  WSL_DISTRIB=Ubuntu              distribution WSL où le dépôt est cloné
  SERVEUR_TTS_WSL=<chemin>        dossier outils_pc/serveur_tts vu depuis WSL (par défaut : déduit de ce script
                                  s'il est lancé depuis \\wsl$\...)
  BOT_SSH=<hôte SSH>              machine du bot si ce n'est pas cet ordinateur (sinon : pas de tunnel)
  TTS_PORT=8179
Le serveur : voix figée voix/bot.pt (créée par creer_voix.py), 16 pas (~1 s par phrase sur une RTX 4070).
#>
param([switch]$Arreter, [switch]$Etat, [string]$Test)

$PORT = if ($env:TTS_PORT) { $env:TTS_PORT } else { 8179 }
$DISTRIB = if ($env:WSL_DISTRIB) { $env:WSL_DISTRIB } else { 'Ubuntu' }
$BOT_SSH = $env:BOT_SSH
$SERVEUR = $env:SERVEUR_TTS_WSL
if (-not $SERVEUR -and $PSScriptRoot -match '^\\\\wsl(\$|\.localhost)\\[^\\]+(\\.*)$') {
    $SERVEUR = ($Matches[2] -replace '\\', '/') + '/serveur_tts'
}
[Console]::OutputEncoding = [Text.Encoding]::UTF8

function Test-Serveur { try { (Invoke-WebRequest "http://127.0.0.1:$PORT/" -UseBasicParsing -TimeoutSec 3).StatusCode -eq 200 } catch { $false } }
function Get-Tunnel { Get-CimInstance Win32_Process -Filter "Name='ssh.exe'" | Where-Object { $_.CommandLine -like "*-R ${PORT}:*" } }
function Get-ServeurWsl { Get-CimInstance Win32_Process -Filter "Name='wsl.exe'" | Where-Object { $_.CommandLine -like '*serveur_tts/lancer.sh*' } }
function Test-DepuisBot {
    $r = ssh -o BatchMode=yes -o ConnectTimeout=8 $BOT_SSH "curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:$PORT/ || curl.exe -s -o NUL -w '%{http_code}' http://127.0.0.1:$PORT/" 2>$null
    return ($r -join '') -match '200'
}

if ($Etat) {
    Write-Host ("Serveur de voix : " + $(if (Test-Serveur) { 'en marche' } else { 'arrêté' }))
    if ($BOT_SSH) {
        Write-Host ("Tunnel vers $BOT_SSH : " + $(if (Get-Tunnel) { 'ouvert' } else { 'fermé' }))
        if (Get-Tunnel) { Write-Host ("Le bot joint la voix : " + $(if (Test-DepuisBot) { 'oui' } else { 'non' })) }
    }
    exit
}

if ($Arreter) {
    Get-Tunnel | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
    wsl -d $DISTRIB -- pkill -f serveur_tts.py 2>$null
    Get-ServeurWsl | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
    Start-Sleep 2
    Write-Host "Voix du bot arrêtée." -ForegroundColor Yellow
    exit
}

if ($Test) {
    if (-not (Test-Serveur)) { Write-Host "Serveur arrêté : lance d'abord voix_bot.ps1" -ForegroundColor Red; exit 1 }
    $out = Join-Path $env:TEMP "voix_bot_test_$(Get-Date -Format HHmmss).wav"
    $t = Measure-Command { Invoke-WebRequest "http://127.0.0.1:$PORT/tts" -Method Post -ContentType 'application/json; charset=utf-8' `
        -Body ([Text.Encoding]::UTF8.GetBytes((@{ text = $Test } | ConvertTo-Json))) -OutFile $out -UseBasicParsing }
    Write-Host ("Phrase générée en {0:N1} s -> {1}" -f $t.TotalSeconds, $out) -ForegroundColor Green
    exit
}

# --- Démarrage
if (-not (Test-Serveur)) {
    if (-not $SERVEUR) { Write-Host "Dossier du serveur inconnu : définir SERVEUR_TTS_WSL (ex. /home/moi/dantek_bot_twitch/outils_pc/serveur_tts)." -ForegroundColor Red; exit 1 }
    Write-Host "Démarrage du serveur de voix (~40 s)…"
    # Bot sur une autre machine : le serveur reste sur 127.0.0.1, le tunnel SSH fait le reste
    Start-Process wsl.exe -WindowStyle Hidden -ArgumentList "-d $DISTRIB -- bash $SERVEUR/lancer.sh"
    $fin = (Get-Date).AddSeconds(120)
    while (-not (Test-Serveur) -and (Get-Date) -lt $fin) { Start-Sleep 3 }
    if (-not (Test-Serveur)) { Write-Host "Le serveur n'a pas démarré : voir serveur.log dans $SERVEUR." -ForegroundColor Red; exit 1 }
}
Write-Host "Serveur de voix prêt (http://127.0.0.1:$PORT)." -ForegroundColor Green

if ($BOT_SSH) {
    if (-not (Get-Tunnel)) {
        Start-Process ssh.exe -WindowStyle Hidden -ArgumentList @('-N', '-o', 'BatchMode=yes', '-o', 'ExitOnForwardFailure=yes',
            '-o', 'ServerAliveInterval=15', '-R', "${PORT}:127.0.0.1:${PORT}", $BOT_SSH)
        Start-Sleep 4
    }
    if (Test-DepuisBot) { Write-Host "Le bot ($BOT_SSH) joint la voix." -ForegroundColor Green }
    else { Write-Host "Tunnel ouvert, mais le bot ne joint pas la voix : la machine $BOT_SSH est-elle allumée ?" -ForegroundColor Red }
}
