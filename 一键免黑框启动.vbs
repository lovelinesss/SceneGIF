Set fso = CreateObject("Scripting.FileSystemObject")
currentDir = fso.GetParentFolderName(WScript.ScriptFullName)
Set ws = CreateObject("WScript.Shell")

If fso.FileExists(currentDir & "\python\pythonw.exe") Then
    pyw = """" & currentDir & "\python\pythonw.exe"""
Else
    pyw = "pythonw.exe"
End If

ws.CurrentDirectory = currentDir
ws.Environment("Process")("PATH") = currentDir & "\bin;" & currentDir & "\python;" & ws.Environment("Process")("PATH")
ws.Run pyw & " """ & currentDir & "\app.py""", 0, False
