' ============================================================
' start_second_brain.vbs — 开机静默自启脚本
'
' 功能：
'   1. 动态锚定当前脚本所在目录（彻底封死路径错误问题）
'   2. 100% 隐式静默启动：无黑窗、无任务栏驻留
'   3. 同时拉起 8000 端口（Pipeline 看板）和 8001 端口（飞书网关）
'
' 用法：
'   双击运行，或者放到 shell:startup 开机自启
' ============================================================

Option Explicit

Dim WshShell, strCurDir, objFSO, strPyBoard, strPyGateway

' 创建必要对象
Set WshShell = CreateObject("WScript.Shell")
Set objFSO = CreateObject("Scripting.FileSystemObject")

' ===== 核心：动态抓取当前 VBS 脚本所在的绝对路径 =====
' 不依赖快捷方式的"起始位置"，不依赖 CurrentDirectory
strCurDir = objFSO.GetParentFolderName(WScript.ScriptFullName)

' ===== 切换工作目录到脚本所在目录 =====
' 这样后续 Python 脚本的相对路径引用全都正确
WshShell.CurrentDirectory = strCurDir

' ===== Python 解释器绝对路径 =====
' VBS 启动的 cmd 环境 PATH 和用户 shell 不同，必须用绝对路径
' 你的 Python 在 Hermes venv 里：E:\hermes-agent\hermes-data\hermes-agent\venv\Scripts\
Dim pythonExe
pythonExe = "E:\hermes-agent\hermes-data\hermes-agent\venv\Scripts\pythonw.exe"

' 如果 pythonw 不存在（比如 venv 被重建），回退到 python.exe
If Not objFSO.FileExists(pythonExe) Then
    pythonExe = "E:\hermes-agent\hermes-data\hermes-agent\venv\Scripts\python.exe"
End If

' 终极兜底：尝试系统 Python
If Not objFSO.FileExists(pythonExe) Then
    pythonExe = "C:\Users\10514\AppData\Local\Microsoft\WindowsApps\python.exe"
End If

' ===== 启动 Pipeline 看板 (8000) =====
strPyBoard = """" & pythonExe & """ """ & strCurDir & "\_tools\pipeline_board.py"""
WshShell.Run strPyBoard, 0, False  ' 0 = 隐藏窗口

' ===== 启动飞书网关 (8001) —— 预留占位 =====
' strPyGateway = pythonCmd & " _tools\feishu_gateway.py"
' WshShell.Run strPyGateway, 0, False

' 清理
Set WshShell = Nothing
Set objFSO = Nothing

' 脚本结束，不弹任何窗口
