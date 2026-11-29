<#
Pilote le bot quand il tourne sur une AUTRE machine Windows (ex. un PC portable), depuis ton PC, par SSH.
Inutile si tout est sur un seul ordinateur (lance simplement le bot : voir le README).

  bot_distant.ps1              lance le bot (ou dit qu'il tourne déjà), puis affiche le démarrage
  bot_distant.ps1 -Arreter     arrête le bot
  bot_distant.ps1 -Relancer    arrête puis relance
  bot_distant.ps1 -Etat        état de la machine du bot, d'Ollama et du bot
  bot_distant.ps1 -Journal     dernières lignes du journal du bot

Réglages (variables d'environnement) :
  BOT_SSH=<hôte SSH>           alias de ~/.ssh/config vers la machine du bot (clé SSH, sans mot de passe)
  BOT_HOTE=<IP>                son adresse sur le réseau local (pour vérifier qu'elle répond)
  OLLAMA_HOTE=<IP>             machine d'Ollama si ce n'est pas celle du bot (sinon : BOT_HOTE)
  BOT_TACHE=DantekBot          tâche planifiée qui lance le bot sur cette machine
  BOT_JOURNAL=<chemin>         journal du bot sur cette machine (ex. C:\Users\moi\dev\logs\bot.log)
Sur la machine du bot : une tâche planifiée qui lance « uv run dantek-bot-twitch » dans le dossier du dépôt, en
écrivant le journal dans BOT_JOURNAL (voir outils_pc/plusieurs_machines/LISEZMOI.md).
#>
param([switch]$Arreter, [switch]$Relancer, [switch]$Etat, [switch]$Journal)

$SSH = $env:BOT_SSH
$HOTE = $env:BOT_HOTE
$OLLAMA = if ($env:OLLAMA_HOTE) { $env:OLLAMA_HOTE } else { $HOTE }
$TACHE = if ($env:BOT_TACHE) { $env:BOT_TACHE } else { 'DantekBot' }
$LOG = $env:BOT_JOURNAL
if (-not $SSH -or -not $HOTE -or -not $LOG) { Write-Host "Définir BOT_SSH, BOT_HOTE et BOT_JOURNAL (voir l'en-tête du script)." -ForegroundColor Red; exit 1 }
[Console]::OutputEncoding = [Text.Encoding]::UTF8

function Test-Port($h, $p) {
    $c = New-Object Net.Sockets.TcpClient
    try { return $c.ConnectAsync($h, $p).Wait(1500) -and $c.Connected } catch { return $false } finally { $c.Dispose() }
}
function Invoke-Distant([string]$cmd) {
    # la machine distante répond en UTF-8 (sinon sa console écrit en cp850 et les accents arrivent cassés)
    $out = ssh -o BatchMode=yes -o ConnectTimeout=8 $SSH "[Console]::OutputEncoding=[Text.Encoding]::UTF8; $cmd" 2>&1
    if ($LASTEXITCODE -eq 255) { throw "SSH vers $SSH a échoué : $out" }  # 255 = connexion ; autre code = erreur de la commande
    return $out
}
# Le bot = uv.exe + python.exe dont la ligne de commande contient dantek-bot-twitch
$PROCESSUS = "Get-CimInstance Win32_Process | Where-Object { (`$_.Name -eq 'python.exe' -or `$_.Name -eq 'uv.exe') -and `$_.CommandLine -like '*dantek-bot-twitch*' }"

function Get-EtatBot {
    $r = Invoke-Distant "@(& { $PROCESSUS }).Count"
    return [int](($r | Select-Object -Last 1) -as [int])
}
function Show-Journal([int]$n = 25) {
    Invoke-Distant "Get-Content '$LOG' -Tail $n -Encoding UTF8" | ForEach-Object { $_ }
}
function Stop-Bot {
    Invoke-Distant "Stop-ScheduledTask $TACHE -ErrorAction SilentlyContinue; & { $PROCESSUS } | ForEach-Object { Stop-Process -Id `$_.ProcessId -Force -ErrorAction SilentlyContinue }" | Out-Null
    Start-Sleep 2
    if ((Get-EtatBot) -eq 0) { Write-Host "Bot arrêté." -ForegroundColor Yellow } else { Write-Host "Le bot tourne encore, vérifie sur $SSH." -ForegroundColor Red }
}
function Start-Bot {
    if ((Get-EtatBot) -gt 0) { Write-Host "Le bot tourne déjà sur $SSH." -ForegroundColor Green; return }
    Invoke-Distant "Start-ScheduledTask $TACHE" | Out-Null
    Write-Host "Démarrage du bot…"
    $fin = (Get-Date).AddSeconds(60)
    do {
        Start-Sleep 3
        $j = Invoke-Distant "if (Test-Path '$LOG') { Get-Content '$LOG' -Tail 40 -Encoding UTF8 }"
        $pret = $j | Select-String 'AutoBot prêt'
        $err = $j | Select-String 'Traceback|OAuth requise|Missing|manquant'
    } until ($pret -or (Get-Date) -gt $fin)
    $j | Select-String 'Token|OAuth|ERROR|Mémoire|prêt|Contexte|subscribe' | ForEach-Object { '  ' + $_.Line.Trim() }
    if ($pret -and -not $err) { Write-Host "Bot lancé et connecté." -ForegroundColor Green }
    elseif ($pret) { Write-Host "Bot lancé, mais une autorisation Twitch est à refaire (voir ci-dessus)." -ForegroundColor Yellow }
    else { Write-Host "Le bot n'a pas dit « prêt » en 60 s : voir le journal (-Journal)." -ForegroundColor Red }
}

# --- Vérifications de base
if (-not (Test-Port $HOTE 22)) {
    Write-Host "La machine du bot ($HOTE) ne répond pas : allumée, sur le réseau, pas en veille ?" -ForegroundColor Red
    exit 1
}
$ollama = Test-Port $OLLAMA 11434
if (-not $ollama) { Write-Host "Attention : Ollama ($OLLAMA) injoignable : les commandes marcheront, pas l'IA." -ForegroundColor Yellow }

if ($Journal) { Show-Journal 40; exit }
if ($Etat) {
    $n = Get-EtatBot
    Write-Host ("Machine du bot : en ligne`nOllama : " + $(if ($ollama) { 'en ligne' } else { 'injoignable' }) + "`nBot : " + $(if ($n -gt 0) { 'en marche' } else { 'arrêté' }))
    exit
}
if ($Arreter) { Stop-Bot; exit }
if ($Relancer) { Stop-Bot }
Start-Bot
