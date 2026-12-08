Set fso = CreateObject("Scripting.FileSystemObject")
Set shell = CreateObject("WScript.Shell")
baseDir = fso.GetParentFolderName(WScript.ScriptFullName)
shell.CurrentDirectory = baseDir
venvPythonw = baseDir & "\.venv\Scripts\pythonw.exe"
If fso.FileExists(venvPythonw) Then
    shell.Run """" & venvPythonw & """ main.py", 0, False
Else
    shell.Run "pythonw.exe main.py", 0, False
End If
