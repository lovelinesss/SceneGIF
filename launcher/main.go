package main

import (
	"bytes"
	"os"
	"os/exec"
	"path/filepath"
	"syscall"
	"unsafe"
)

func showMessage(title, text string) {
	user32 := syscall.NewLazyDLL("user32.dll")
	msgBox := user32.NewProc("MessageBoxW")
	tPtr, _ := syscall.UTF16PtrFromString(title)
	mPtr, _ := syscall.UTF16PtrFromString(text)
	msgBox.Call(0, uintptr(unsafe.Pointer(mPtr)), uintptr(unsafe.Pointer(tPtr)), 0x10)
}

func fileExists(p string) bool {
	info, err := os.Stat(p)
	return err == nil && !info.IsDir()
}

func main() {
	exePath, err := os.Executable()
	if err != nil {
		showMessage("SceneGIF 错误", "无法获取程序运行目录。")
		return
	}
	dir := filepath.Dir(exePath)
	os.Chdir(dir)

	// Inject environment variables
	binDir := filepath.Join(dir, "bin")
	pyDir := filepath.Join(dir, "python")
	os.Setenv("PATH", binDir+";"+pyDir+";"+os.Getenv("PATH"))
	os.Setenv("PYTHONPATH", dir+";"+filepath.Join(dir, "vendor"))
	os.Setenv("PYTHONIOENCODING", "utf-8")
	os.Setenv("PYTHONUTF8", "1")

	// Find python interpreter
	var pyBin string
	candidates := []string{
		filepath.Join(pyDir, "pythonw.exe"),
		filepath.Join(pyDir, "python.exe"),
	}

	for _, c := range candidates {
		if fileExists(c) {
			pyBin = c
			break
		}
	}

	if pyBin == "" {
		if path, err := exec.LookPath("pythonw"); err == nil {
			pyBin = path
		} else if path, err := exec.LookPath("python"); err == nil {
			pyBin = path
		}
	}

	if pyBin == "" {
		showMessage("SceneGIF 启动提示", "未找到可运行的 Python 环境！\n\n请确认当前目录下的 python 文件夹完整，或者系统已安装 Python。")
		return
	}

	appScript := filepath.Join(dir, "app.py")
	if !fileExists(appScript) {
		showMessage("SceneGIF 启动提示", "未在当前目录找到主程序 app.py，请确认文件完整。")
		return
	}

	cmd := exec.Command(pyBin, appScript)
	cmd.Dir = dir
	cmd.SysProcAttr = &syscall.SysProcAttr{
		CreationFlags: 0x08000000, // CREATE_NO_WINDOW
	}

	var outBuf bytes.Buffer
	var errBuf bytes.Buffer
	cmd.Stdout = &outBuf
	cmd.Stderr = &errBuf

	err = cmd.Run()
	if err != nil {
		errMsg := errBuf.String()
		if errMsg == "" {
			errMsg = outBuf.String()
		}
		if errMsg == "" {
			errMsg = err.Error()
		}
		_ = os.WriteFile(filepath.Join(dir, "scenegif_error.log"), []byte(errMsg), 0644)
		showMessage("SceneGIF 运行提示", "主程序异常退出:\n\n"+errMsg)
	}
}
