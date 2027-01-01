; ============================================================
; 课程表 · Inno Setup 安装脚本
; 生成 Setup.exe 安装程序
; ============================================================
#define MyAppName "课程表"
#define MyAppVersion "4.1.0.4"
#define MyAppPublisher "七年级10班"
#define MyAppExeName "ClassSchedule.exe"
#define MyStudentName "ClassSchedule_Student.exe"
#define MyDutyName "ClassSchedule_Duty.exe"
#define MyViewerName "ClassSchedule_Viewer.exe"
#define MyBackendName "ClassSchedule_Backend.exe"
#define MyOverlayName "ClassSchedule_Overlay.exe"
#define MyHomeworkName "ClassSchedule_Homework.exe"
#define MyBallName "ClassSchedule_Ball.exe"
#define MyAppRegName "ClassSchedule"

[Setup]
; 基本信息
AppId={{B8E3A4F2-9C1D-4E55-A6B7-7F2D1F8A3C4E}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL=https://example.com/
DefaultDirName={autopf}\{#MyAppName}
DefaultGroupName={#MyAppName}
AllowNoIcons=yes
OutputDir=installer
OutputBaseFilename=ClassSchedule_Setup_{#MyAppVersion}
SetupIconFile=assets\app.ico
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
PrivilegesRequired=lowest
; 自动更新时以 /SILENT 运行，需要安装程序自行关闭正在运行的程序
CloseApplications=yes
RestartApplications=no
UninstallDisplayIcon={app}\{#MyAppExeName}

; 许可 / 自述（可选，没有就注释掉）
; LicenseFile=LICENSE.txt
; InfoBeforeInstall=README.txt

; [Languages]
; 使用默认 English（Inno Setup 内置）
; 如果以后下载了中文语言包，改为：
;   Name: "chinesesimplified"; MessagesFile: "compiler:Languages\ChineseSimplified.isl"

[Files]
; 四端入口 + 后台/倒计时/作业/悬浮球（onedir 启动器，本身很小）
Source: "dist\{#MyAppExeName}";         DestDir: "{app}"; Flags: ignoreversion
Source: "dist\{#MyStudentName}";        DestDir: "{app}"; Flags: ignoreversion
Source: "dist\{#MyDutyName}";           DestDir: "{app}"; Flags: ignoreversion
Source: "dist\{#MyViewerName}";         DestDir: "{app}"; Flags: ignoreversion
Source: "dist\{#MyBackendName}";        DestDir: "{app}"; Flags: ignoreversion
Source: "dist\{#MyOverlayName}";        DestDir: "{app}"; Flags: ignoreversion
Source: "dist\{#MyHomeworkName}";       DestDir: "{app}"; Flags: ignoreversion
Source: "dist\{#MyBallName}";           DestDir: "{app}"; Flags: ignoreversion
; 全部 EXE 共用的 Python 运行时，只打包一份
Source: "dist\_internal\*";             DestDir: "{app}\_internal"; Flags: ignoreversion recursesubdirs createallsubdirs
; C++ 核心 DLL：与 exe 同目录（core/native.py 按 exe 所在目录查找）
Source: "dist\timetable_core.dll";      DestDir: "{app}"; Flags: ignoreversion
; 业务代码与版本清单（分层目录：app\core app\view …，补丁按 app/ 下的相对路径替换）
Source: "dist\app\*";                  DestDir: "{app}\app"; Flags: ignoreversion recursesubdirs createallsubdirs
; 插件目录：运行期自动扫描，可与第三方插件共存
Source: "dist\plugins\*";               DestDir: "{app}\plugins"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "dist\version.json";            DestDir: "{app}"; Flags: ignoreversion
; 官网总图标：自动更新窗口任务栏图标统一使用，不用四端身份图标
Source: "dist\app.ico";                 DestDir: "{app}"; Flags: ignoreversion
; 默认名单：仅在目标文件不存在时写入，升级/重装不会覆盖真实积分
Source: "dist\class_data.txt";          DestDir: "{app}"; Flags: onlyifdoesntexist skipifsourcedoesntexist
Source: "dist\student_data.txt";        DestDir: "{app}"; Flags: onlyifdoesntexist skipifsourcedoesntexist
Source: "dist\group_data.txt";          DestDir: "{app}"; Flags: onlyifdoesntexist skipifsourcedoesntexist

[Icons]
; 开始菜单 → 四端入口（各带自己的图标，避免显示默认白图标）
Name: "{group}\{#MyAppName} · 教师端";   Filename: "{app}\{#MyAppExeName}";  IconFilename: "{app}\{#MyAppExeName}"
Name: "{group}\{#MyAppName} · 学生端";   Filename: "{app}\{#MyStudentName}"; IconFilename: "{app}\{#MyStudentName}"
Name: "{group}\{#MyAppName} · 值日生端"; Filename: "{app}\{#MyDutyName}";    IconFilename: "{app}\{#MyDutyName}"
Name: "{group}\{#MyAppName} · 查看信息"; Filename: "{app}\{#MyViewerName}";  IconFilename: "{app}\{#MyViewerName}"
; 开始菜单 → 卸载
Name: "{group}\卸载 {#MyAppName}"; Filename: "{uninstallexe}"
; 桌面快捷方式（可选，询问用户）
Name: "{autodesktop}\{#MyAppName} · 教师端";   Filename: "{app}\{#MyAppExeName}";  IconFilename: "{app}\{#MyAppExeName}";  Tasks: desktopicon
Name: "{autodesktop}\{#MyAppName} · 学生端";   Filename: "{app}\{#MyStudentName}"; IconFilename: "{app}\{#MyStudentName}"; Tasks: desktopicon
Name: "{autodesktop}\{#MyAppName} · 值日生端"; Filename: "{app}\{#MyDutyName}";    IconFilename: "{app}\{#MyDutyName}";    Tasks: desktopicon
Name: "{autodesktop}\{#MyAppName} · 查看信息"; Filename: "{app}\{#MyViewerName}";  IconFilename: "{app}\{#MyViewerName}";  Tasks: desktopicon

[Tasks]
Name: "desktopicon"; Description: "创建四个入口的桌面快捷方式"; GroupDescription: "附加图标:"; Flags: unchecked
Name: "startbackend"; Description: "启动后台服务（建议勾选）"; GroupDescription: "安装后立即:"; Flags: checkedonce

[Run]
; 安装完成后可选：启动后台服务（用户勾选 startbackend）
Filename: "{app}\{#MyBackendName}"; Description: "启动后台服务"; Flags: nowait postinstall skipifsilent unchecked; OnlyBelowVersion: 0; Check: WizardIsTaskSelected('startbackend')
; 启动教师端主界面
Filename: "{app}\{#MyAppExeName}"; Description: "打开课程表 · 教师端"; Flags: nowait postinstall skipifsilent unchecked

[Registry]
; 注册开机自启（HKCU，不需要管理员权限）
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "{#MyAppRegName}"; ValueData: """{app}\{#MyBackendName}"""; Flags: uninsdeletevalue

[UninstallDelete]
; 只清理程序自身的运行时代码目录，绝不删除用户数据（名单 / 积分 / 卫生 / 密钥 / 插件数据）
Type: filesandordirs; Name: "{app}\_internal"
Type: filesandordirs; Name: "{app}\app"
Type: files; Name: "{app}\version.json"
Type: files; Name: "{app}\app.ico"
Type: files; Name: "{app}\timetable_core.dll"

[Code]
// 安装/升级前先停掉正在运行的程序，否则 exe 被占用无法覆盖
function InitializeSetup: Boolean;
var
  ResultCode: Integer;
begin
  Exec('taskkill.exe', '/F /IM ClassSchedule.exe', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
  Exec('taskkill.exe', '/F /IM ClassSchedule_Student.exe', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
  Exec('taskkill.exe', '/F /IM ClassSchedule_Duty.exe', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
  Exec('taskkill.exe', '/F /IM ClassSchedule_Viewer.exe', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
  Exec('taskkill.exe', '/F /IM ClassSchedule_Backend.exe', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
  Exec('taskkill.exe', '/F /IM ClassSchedule_Overlay.exe', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
  Exec('taskkill.exe', '/F /IM ClassSchedule_Homework.exe', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
  Exec('taskkill.exe', '/F /IM ClassSchedule_Ball.exe', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
  Sleep(600);
  Result := True;
end;

// 卸载前先杀掉后台进程，否则 exe 被锁删不掉
function InitializeUninstall: Boolean;
var
  ResultCode: Integer;
begin
  Result := True;
  // 停掉可能在跑的全部 EXE
  Exec('taskkill.exe', '/F /IM ClassSchedule.exe', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
  Exec('taskkill.exe', '/F /IM ClassSchedule_Student.exe', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
  Exec('taskkill.exe', '/F /IM ClassSchedule_Duty.exe', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
  Exec('taskkill.exe', '/F /IM ClassSchedule_Viewer.exe', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
  Exec('taskkill.exe', '/F /IM ClassSchedule_Backend.exe', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
  Exec('taskkill.exe', '/F /IM ClassSchedule_Overlay.exe', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
  Exec('taskkill.exe', '/F /IM ClassSchedule_Homework.exe', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
  Exec('taskkill.exe', '/F /IM ClassSchedule_Ball.exe', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
  Sleep(500);
end;

// 安装后提示用户数据位置
procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssPostInstall then begin
    // 用户数据目录不存在则创建，让 EXE 第一次运行时能写进去
    ForceDirectories(ExpandConstant('{userappdata}\{#MyAppName}'));
  end;
end;
