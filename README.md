# Auto DJ
Offline automatic DJ mixer for Ubuntu. Use only music and video you have rights to.

## Publish on GitHub
1. Create an empty repository named `auto-dj` on github.com.
2. In this folder:

       git init
       git add auto_dj.py build_deb.sh README.md .gitignore
       git commit -m "Auto DJ 3.0"
       git branch -M main
       git remote add origin https://github.com/YOUR_NAME/auto-dj.git
       git push -u origin main

   GitHub asks for a personal access token instead of your password.
3. On the repository page: Releases > Draft a new release > tag `v3.0.0` >
   attach `dist/auto-dj.deb` > Publish.

Download link (public repository):
https://github.com/YOUR_NAME/auto-dj/releases/latest/download/auto-dj.deb

## Install on Ubuntu
    cd ~/Downloads
    sudo apt update
    sudo apt install ./auto-dj.deb

Open "Auto DJ" from the apps menu, or run `auto-dj`.
# auto-dj-mix
