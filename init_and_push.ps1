# ============================================================
#  init_and_push.ps1
#  Lance ce script depuis le dossier "files" du projet.
#  Il initialise le repo git et pousse vers GitHub.
# ============================================================

# Se placer dans le dossier du script (= dossier "files")
Set-Location $PSScriptRoot

Write-Host "`n[1/6] Initialisation du repo git..." -ForegroundColor Cyan
git init
git branch -M main

Write-Host "`n[2/6] Ajout du remote GitHub..." -ForegroundColor Cyan
# Supprimer l'ancien remote s'il existe déjà (ignorer l'erreur si absent)
git remote remove origin 2>&1 | Out-Null
git remote add origin git@github.com:Lucid-Project-Official/QuickFragClipingTest.git

Write-Host "`n[3/6] Staging des fichiers..." -ForegroundColor Cyan
git add .

Write-Host "`n[4/6] Verification de ce qui sera commite :" -ForegroundColor Yellow
git status

Write-Host "`n[5/6] Commit initial..." -ForegroundColor Cyan
git commit -m "feat: initial commit - CS2 Auto Clipper pipeline"

Write-Host "`n[6/6] Push vers GitHub..." -ForegroundColor Cyan
git push -u origin main

Write-Host "`nRepo pousse avec succes !" -ForegroundColor Green
Write-Host "Voir : https://github.com/Lucid-Project-Official/QuickFragClipingTest" -ForegroundColor Green
