<div align="center">

<img src="simge.png" width="96" alt="">

# Time Travel

### With Time Travel, introduce your 21st-century system to the 20th century: the year 1992.

**New-generation system, old-generation look.**

A brand-new desktop for Linux in the style of Windows 3.1, built from scratch.

**English** · [Türkçe](OKUBENI.md)

![License](https://img.shields.io/badge/license-GPL--3.0-000080)
![Version](https://img.shields.io/badge/version-3.0-008080)
![Tested on](https://img.shields.io/badge/tested%20on-Fedora%2045-808080)

![Time Travel with programs open](resim/programlar-en.png)

</div>

## 1992 is back. This time it has Wi-Fi.

**No start button. No taskbar. No notifications jumping out of the corner.**
Just grey windows, navy title bars, pixel icons and programs that wait quietly.
Underneath, it is a computer from today.

## A familiar desktop, a computer from today

![Desktop](resim/masaustu-en.png)

Main, Accessories, Games and Control Panel sit on the desktop as program groups.
The programs already installed on your computer show up here too, with their own icons.

| Left over from 1992 | Arrived from today |
|---|---|
| Program groups | Wayland, with XWayland for X11 programs |
| File Manager with drive letters | USB sticks, phones, network shares |
| Control Panel | Wi-Fi, Bluetooth, VPN, second display |
| Hourglass and beeps | Flatpak and system updates |
| A password box | Lock screen, tray icons, multiple desktops |
| A volume knob | Volume in 1% steps, up to 200% (with a warning above 100%) |
| A single keyboard | Second keyboard layout, on-screen keyboard in many languages |

## Programs included

- **Write:** opens and saves Word documents, exports PDF
- **Paint:** a drawing program with layers
- **File Manager, Terminal, Notes, Calendar, Clock, Calculator**
- **Music Player, Video Player, Internet Radio, Sound Recorder**
- **Screenshot:** pictures and video
- **Backup, Disk Manager, Updates, Add or Remove Programs**

## And, of course, games

![Solitaire, Minesweeper, Snake and Piano](resim/oyunlar-en.png)

Solitaire. Minesweeper. Snake. Even a piano. For lunch breaks that never end.

## Someone lives on this desktop

![Pets on the desktop: the chat window, the adoption window and a saluting family](resim/hayvanlar-en.png)

Two cats, Gece and Pamuk, walk around between your windows. Turn them on in Accessories, Pets.

- **208 animals:** from cats and Kangal dogs to penguins, whales, insects and dinosaurs, many of them with their own breeds and species
- **They live:** they get hungry, thirsty and sleepy, play with a yarn ball, and learn to trust you
- **A family:** call their mate and four babies; the babies grow up
- **Chat:** right-click, "Chat". They tell facts about themselves, open programs for you and tell jokes. It all runs on your computer
- **Clothes and accessories:** hats, suits, dresses, glasses, uniforms, each worn where it belongs
- **Salute:** animals in uniform salute together, with a command and a march

![All 208 animals](resim/turler.png)

They are off until you turn them on.

## Game Mode, for the sofa

![Game Mode](resim/oyunmodu-en.png)

A full-screen game interface, made for a controller. The games in the picture are examples.

- Lists your Steam, Lutris, Heroic (Epic, GOG), Bottles, itch and Prism Launcher games in one library
- Installs the stores it needs with one click
- Works entirely with a controller: pointer, on-screen keyboard and theme choice included
- Its own themes, sounds and favourites

Open it from Control Panel, or with a right-click on the desktop. It is off until you turn it on.

## There was no dark mode in 1992. There is now.

![Dark colors](resim/renkler-en.png)

Window interiors, title bars, buttons, folders and scroll bars each have their own color.
You can even give every program a different one.

## 71 languages

![The welcome screen asks for your language](resim/diller-en.png)

On the first start a welcome screen asks for your language (your computer's language is preselected). It appears once; you can open it again from Control Panel, Language.

**All 71 languages are complete:** Turkish, English, German, French, Spanish, Portuguese, Italian, Dutch, Polish, Russian, Ukrainian, Azerbaijani, Swedish, Norwegian, Danish, Finnish, Estonian, Czech, Slovak, Hungarian, Romanian, Croatian, Bosnian, Serbian, Slovenian, Macedonian, Bulgarian, Greek, Lithuanian, Latvian, Catalan, Galician, Afrikaans, Uzbek, Kazakh, Kyrgyz, Persian, Hebrew, Belarusian, Icelandic, Basque, Welsh, Irish, Swahili, Hindi, Urdu, Marathi, Nepali, Georgian, Armenian, Mongolian, Bengali, Gujarati, Punjabi, Tamil, Telugu, Malayalam, Sinhala, Thai, Lao, Khmer, Amharic, Zulu, Vietnamese, Filipino, Indonesian, Malay, Arabic, Chinese, Japanese and Korean.

The animals speak them too: chat and the introductions of all 208 animals are in every language. The texts about individual breeds are in Turkish and English only for now.

Native speakers have not checked the translations yet, so corrections are welcome.

---

> Tested only on **Fedora 45**. It may work on other distributions, but that is untested. Back up your files before
> installing and keep your current desktop (KDE, GNOME…).

It is a desktop, not an operating system: it installs on top of your Linux and can be removed again. Run it in two ways:

- **As its own session:** choose "Time Travel" on the login screen.
- **Inside a window:** from the application menu while KDE or GNOME is running.

It does not touch your KDE or GNOME settings.

## Install and update

    git clone https://github.com/DrBayStock/zamanda-yolculuk-time-travel
    cd zamanda-yolculuk-time-travel
    bash kur.sh

The script installs missing packages, copies the program to `/opt/zamanda-yolculuk` and adds the session to the
login screen. It asks for your password. Log out, then pick "Time Travel" from the session list.
To update, run `kur.sh` of the new version.

It also adds one sudo setting, /etc/sudoers.d/zamanda-yolculuk, so that stars appear while you type your sudo password in a terminal. This applies to the whole system, and uninstalling removes it.

**Tested only on Fedora.** The script also contains commands for Debian/Ubuntu/Mint, Arch/Manjaro and openSUSE,
but they have not been tried on a real computer. If you try one, please open an issue and tell how it went.

To remove it:

    zamanda-yolculuk remove

## If something goes wrong

1. Press Ctrl+Alt+Delete and choose to log out.
2. If that fails: Ctrl+Alt+F3, sign in, then run `loginctl terminate-user $USER`
3. Choose your old desktop on the login screen. The log is `~/.local/share/zamanda-yolculuk/oturum.log`.
   Remove personal details before you share it.

## Known issues

- Programs that draw their own title bar keep their own colors.
- KWallet may ask for its password if the login screen does not pass it on.
- Disk Manager can format disks, and formatting cannot be undone.

## License

GPL-3.0, see `LICENSE`. The fonts (Pixelify Sans, DM Mono: SIL Open Font License) and xterm.js (MIT) keep their
own licenses, found in their folders.

Sources used for texts and data: Unicode CLDR (emoji names, alphabets), Wikidata, GBIF, IUCN, AnAge and EltonTraits
(animal facts), xkeyboard-config (keyboard layouts), jieba, pypinyin, OpenCC and IPADIC (Chinese and Japanese typing).
Radio stations come from radio-browser.info, exchange rates from the Central Bank of Turkey.

This project is not affiliated with Microsoft. Windows is a trademark of Microsoft. The icons and sounds were made
for this project, no Microsoft files are used.
