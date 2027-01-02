// Secret Guard 的 OpenCode 插件。由 install.py 复制到 OpenCode 的插件目录，文件名 ldt-secret-guard.js。
// 这里只转发事件，判断都在 ldt-secret-guard.py 的 decide_opencode，两边的字段要一起改。
// 守卫出错、超时或输出异常时放行，只写一行日志：守卫故障不能让所有工具不可用。
import { spawn } from "node:child_process"
import { homedir } from "node:os"
import { join } from "node:path"

// 安装器按这段路径判断插件是否还在引用守卫，要保持完整的字面量。
const GUARD = join(homedir(), ".local/share/ldt-secret-guard/ldt-secret-guard.sh")
const TIMEOUT_MS = 10000

function runGuard(payload) {
  return new Promise((resolve, reject) => {
    const child = spawn("bash", [GUARD, "opencode"], {
      stdio: ["pipe", "pipe", "pipe"],
      timeout: TIMEOUT_MS,
      killSignal: "SIGKILL",
    })
    const stdout = []
    const stderr = []
    child.stdout.on("data", (chunk) => stdout.push(chunk))
    child.stderr.on("data", (chunk) => stderr.push(chunk))
    child.on("error", reject)
    child.on("close", (code, signal) => {
      const note = Buffer.concat(stderr).toString("utf8").trim()
      if (note) console.error(note)
      if (code !== 0) reject(new Error(`守卫退出码 ${code}，信号 ${signal}`))
      else resolve(Buffer.concat(stdout).toString("utf8").trim())
    })
    // 守卫没读完输入就退出时会触发 EPIPE，不处理会让 OpenCode 进程崩溃。结果以 close 为准。
    child.stdin.on("error", () => {})
    child.stdin.end(JSON.stringify(payload))
  })
}

async function check(payload) {
  let result
  try {
    const output = await runGuard(payload)
    result = output ? JSON.parse(output) : undefined
  } catch (error) {
    // 只写错误类型和退出码，JSON 解析错误的说明里可能带有输出原文。
    const detail = error instanceof SyntaxError ? "输出不是 JSON" : error.message
    console.error(`ldt-secret-guard: 守卫没有正常运行（${detail}），本次放行`)
    return
  }
  // OpenCode 没有专门的拒绝接口，钩子抛出异常就会中止这次操作。
  if (result?.decision === "deny") throw new Error(result.reason)
}

export default {
  id: "ldt-secret-guard",
  async setup(ctx) {
    const cwd = ctx.location?.directory
    await ctx.tool.hook("execute.before", (event) =>
      check({ event: "tool", tool: event.tool, input: event.input, cwd }),
    )
    await ctx.session.hook("prompt", (event) =>
      check({
        event: "prompt",
        text: event.prompt.text ?? "",
        files: (event.prompt.files ?? []).map((file) => file.uri),
        cwd,
      }),
    )
  },
}
