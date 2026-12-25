; SceneGIF Windows Lite Graphical Installer (Inno Setup 6)
; Compiles cleanly on English or Chinese Windows runners (UTF-8 with BOM).
; Installs to per-user writable {localappdata}\SceneGIF by default so hot-updates,
; local AI models, portable llama-server, and SQLite databases never hit UAC locks.

#ifndef MyAppVersion
  #define MyAppVersion "1.2.2"
#endif

#define MyAppName "SceneGIF 智能分镜提取"
#define MyAppShortName "SceneGIF"
#define MyAppPublisher "SceneGIF"
#define MyAppURL "https://github.com/lovelinesss/SceneGIF"
#define MyAppExeName "SceneGIF.exe"

[Setup]
AppId={{B4E8F1A2-7C39-4D8E-9A51-6F0C2E8D4B19}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} v{#MyAppVersion} (轻量无模型版)
AppPublisher={#MyAppPublisher}
AppPublisherURL={#MyAppURL}
AppSupportURL={#MyAppURL}/releases
AppUpdatesURL={#MyAppURL}/releases
DefaultDirName={localappdata}\{#MyAppShortName}
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\dist
OutputBaseFilename=SceneGIF-Windows-x64-Lite-Setup
SetupIconFile=..\SceneGIF.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
UninstallDisplayName={#MyAppName} v{#MyAppVersion}
Compression=lzma2/normal
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes
RestartApplications=no
DisableWelcomePage=no

[Languages]
; Built-in Default.isl guarantees zero external .isl dependency on GitHub Actions windows-latest;
; all user-visible wizard strings are localized cleanly into Simplified Chinese below.
Name: "chinesesimplified"; MessagesFile: "compiler:Default.isl"

[Messages]
SetupAppTitle=安装 - {#MyAppName}
SetupWindowTitle=安装 - {#MyAppName} v{#MyAppVersion}
ButtonBack=< 上一步(&B)
ButtonNext=下一步(&N) >
ButtonInstall=立即安装(&I)
ButtonCancel=取消
ButtonFinish=完成(&F)
ButtonBrowse=浏览(&R)...
ButtonYes=是(&Y)
ButtonNo=否(&N)
ButtonOK=确定
WelcomeLabel1=欢迎安装 [name]
WelcomeLabel2=本向导将在您的电脑上安装 [name/ver]（轻量无模型版）。%n%n· 体积轻巧，已内置 FFmpeg 与 Chrome/Edge 浏览器插件源码%n· 首次打开后将自动引导您通过国内高速源一键下载本地 AI 模型（GPU 加速版 + 语音 + 字幕）%n· 后续更新支持软件内秒级热更新，无需重复重装%n%n点击「下一步」继续安装。
WizardSelectDir=选择安装位置
SelectDirDesc=您希望将 [name] 安装到哪里？
SelectDirLabel3=安装程序将把 [name] 安装到以下目录（默认用户可写目录，避免权限报错）。
SelectDirBrowseLabel=如需更改目录请点击「浏览」，否则请直接点击「下一步」。
DiskSpaceMBLabel=至少需要 [mb] MB 可用磁盘空间。
WizardSelectTasks=选择附加任务
SelectTasksDesc=您希望安装程序同时执行哪些附加任务？
SelectTasksLabel2=勾选您需要的附加选项，然后点击「下一步」。
WizardReady=准备就绪，开始安装
ReadyLabel1=安装程序已准备好在您的电脑上安装 [name]。
ReadyLabel2a=点击「立即安装」开始安装，或点击「上一步」修改安装路径。
ReadyMemoDir=目标安装目录：
ReadyMemoTasks=附加任务：
WizardInstalling=正在安装
InstallingLabel=正在解压并配置 [name]，请稍候...
FinishedHeadingLabel=[name] 安装完成
FinishedLabelNoIcons=安装程序已成功将 [name] 安装到您的电脑中。
FinishedLabel=安装程序已成功将 [name] 安装到您的电脑中。您可以通过桌面快捷方式启动软件。
ClickFinish=点击「完成」退出安装向导。
ConfirmUninstall=您确定要卸载 %1 吗？（您自行下载的模型和历史数据可按需保留）
UninstalledAll=%1 已从您的电脑中成功卸载。
StatusExtractFiles=正在释放程序文件...
StatusCreateIcons=正在创建快捷方式...
StatusCreateIniEntries=正在写入配置...
ExitSetupTitle=退出安装
ExitSetupMessage=安装尚未完成。如果现在退出，程序将不会被安装。%n%n您确定要退出安装向导吗？

[Tasks]
Name: "desktopicon"; Description: "创建桌面快捷方式 (&D)"; GroupDescription: "附加快捷方式："

[Files]
Source: "..\dist\SceneGIF\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "首次使用与安装说明.txt"; DestDir: "{app}"; Flags: ignoreversion

[Dirs]
Name: "{app}\models"
Name: "{app}\data"

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; WorkingDir: "{app}"
Name: "{group}\浏览器插件目录 (Chrome 与 Edge)"; Filename: "{app}\browser_extension"
Name: "{group}\首次使用与安装说明"; Filename: "{app}\首次使用与安装说明.txt"
Name: "{group}\卸载 {#MyAppShortName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#MyAppShortName}"; Filename: "{app}\{#MyAppExeName}"; WorkingDir: "{app}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "立即启动 SceneGIF（首次打开自动引导一键下载本地模型）"; Flags: nowait postinstall skipifsilent
