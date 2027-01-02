# Secret Guard

用 Agent 的钩子阻止大模型读写 `.env`、私钥和登录凭据 `auth.json`。守卫在工具执行前检查路径和命令，命中就拒绝，并告诉模型可以怎么做。Python 3.9 以上，只用标准库，不联网。

它防的是误读，不是安全边界。

## 目录

[支持的 Agent](#支持的-agent) · [安装、卸载、查看](#安装卸载查看) · [注意事项](#各-agent-的注意事项) · [拦什么](#拦什么) · [拦不住什么](#拦不住什么) · [新增 Agent](#新增-agent) · [测试](#测试)

## 支持的 Agent

自动化测试覆盖全部 Agent：安装往返，读、写、搜索、终端、MCP 的拦截和放行，非法输入放行。真机一栏另记。私钥和 `auth.json` 只在 Claude Code 里实测过，其余各家只测过 `.env`。

| Agent | `--agent` | 写入的文件 | 真机 |
|---|---|---|---|
| Claude Code | `claude` | `~/.claude/settings.json` | 实测 2.1.358：`.env`、私钥和 `auth.json` 的读和终端命令都拦下，证书和其他同名文件放行。写、改、搜索和 `@` 引用未实测 |
| Codex | `codex` | `~/.codex/hooks.json` | 部分实测。0.180.0 里，同样写法的条目拦下过读、改和终端命令，模板放行。测试时用参数跳过了信任确认，确认信任后的正常使用未实测 |
| Antigravity | `antigravity` | `~/.gemini/config/hooks.json` | 实测 `agy` 1.6.6：读、写、改和终端命令都拦下，模板放行。桌面端未实测 |
| CodeBuddy | `codebuddy` | `~/.codebuddy/settings.json` | 实测 2.190.0：读、写、改、搜索、终端和 `@` 引用都拦下，模板放行。MCP 未实测 |
| OpenCode | `opencode` | `~/.config/opencode/plugins/ldt-secret-guard.js` | 实测 2.3.0：读、写、改、搜索、终端、`@` 引用和 `run -f` 都拦下，模板放行。补丁工具、MCP 和界面里的附件未实测 |
| Cursor | `cursor` | `~/.cursor/hooks.json` | 未实测。依据文档和 3.36.19 的源码 |
| Qoder CN | `qoder-cn` | `~/.qoder-cn/settings.json` | 未实测。依据文档 |

改过配置目录的，按各自的环境变量找：`CLAUDE_CONFIG_DIR`、`CODEX_HOME`、`CODEBUDDY_CONFIG_DIR`、`OPENCODE_CONFIG_DIR`（其次 `XDG_CONFIG_HOME`）、`QODERCN_CONFIG_DIR`。

已在 macOS 的 Python 3.9.6 和 3.14.6 上测试。Linux 未验证，不支持 Windows。

## 安装、卸载、查看

平时对 Agent 说「配置这台电脑，装上密钥守卫」，由 `ldt-init` 来装。也可以自己从工具包仓库的根目录运行下面的命令。整个 `hooks/secret-guard/` 可以复制到别处用，不依赖本仓其他文件。

```sh
tool="$PWD/hooks/secret-guard/scripts/install.py"

python3 -I -B "$tool" status
python3 -I -B "$tool" install --agent claude --dry-run
python3 -I -B "$tool" install --agent claude --agent codex
python3 -I -B "$tool" install --all
python3 -I -B "$tool" uninstall --agent codex
```

- `install` 和 `uninstall` 必须指定目标。`--all` 表示本机检测到的全部已支持 Agent。
- `--dry-run` 只显示要改什么。三个子命令都支持 `--json`。
- 退出码 0 表示成功，1 表示至少一个 Agent 失败，2 表示参数错误。一个失败不影响其余的。
- 更新守卫就是重新运行 `install`。没有变化时不写文件，也不产生备份。

守卫文件复制到 `~/.local/share/ldt-secret-guard/`，配置里的命令指向那里。移动仓库或切换分支不影响已安装的守卫。同目录的 `manifest.json` 记录装过的文件哈希和写过的配置，用来分清旧版本和被改过的文件。

安装后可以这样确认：新建一个只有假内容的 `.env`，新开会话让 Agent 读它，应当看到以「已拦截」开头的说明。

### 怎么改配置

- 靠命令里的脚本文件名 `ldt-secret-guard.sh` 识别自己的条目。已有条目指向别处时在原位置替换，旧脚本不删，只提示。
- 其他钩子、键、顺序和未知字段原样保留。常见缩进会照原样写回，做不到时会提示。
- 写之前备份为 `<文件>.bak-<YYYYMMDD-HHMMSS>`，再原子替换。配置是软链接时改它指向的文件，备份放在链接旁边。
- 遇到注释、重复键、不认识的结构，或读取后被别的程序改过，就拒绝并说明，不改那份配置。
- 独占一个分组时，`matcher` 会更新成推荐值。和别人的钩子同在一个分组时不改，只提示。
- 卸载时先移除条目。没有配置再引用后，才删守卫文件。安装时新建的配置文件只清空，不删除。
- 守卫文件和 OpenCode 插件被改过的，安装时先备份再更新，卸载时保留。插件目录里的其他文件不动。

### 状态的含义

`status` 只看配置和文件，不能判断 Agent 有没有真的运行钩子。

| `state` | 含义 | 处理 |
|---|---|---|
| `not_detected`、`not_installed` | 没有这个 Agent，或没有安装 | |
| `current` | 已安装，最新 | |
| `outdated`、`modified` | 守卫文件是旧版本，或被改过 | 重新 `install`。被改过的会先备份 |
| `script_missing` | 有条目，但脚本不在 | 重新 `install` |
| `other_location` | 条目指向别的位置 | 重新 `install`，再自己决定是否删旧脚本 |
| `entry_differs` | 条目或插件缺一部分，或与当前版本不同 | 看提示。重新 `install` 后仍有，就手工调整分组 |
| `error` | 配置读不了或结构不认识 | 照提示手工修好再装 |

## 各 Agent 的注意事项

- **Codex**：新增或改动条目后，要在 Codex 里运行 `/hooks` 确认信任，没有确认的钩子不会运行。Codex 按条目在文件里的位置记录信任，所以安装器把新条目追加到末尾。卸载时排在后面的条目会前移，也要重新确认。
- **OpenCode**：装的是一个插件，只负责把事件转给守卫。装好后重启 OpenCode。
- **Cursor**：默认还会执行 `~/.claude/settings.json` 里的钩子。Claude Code 的条目遇到 Cursor 的事件会安静放行，要拦就得单独装 `cursor`。
- **Cursor 放行时**，守卫不输出任何内容，也就不影响原本要用户确认的操作。
- **检测**：Claude Code 和 Codex 看配置目录。Antigravity 看 `~/.gemini` 下的 `config`、`antigravity` 或 `antigravity-cli`，因为 `~/.gemini` 可能只属于 Gemini CLI。其余几个的目录常由别的工具预先建好，所以只认它们自己运行时写的文件，或 `PATH` 里的命令。

## 拦什么

| 受保护的文件 | 说明 |
|---|---|
| `.env`、`.env.*`、`.*.env` | 不分大小写。以 `.example` 结尾的放行，`config.env` 这类不以点开头的也放行 |
| `.dbmeta/db-readonly/` 下的 `setup.sql` 和 `userlist-fragment.txt` | 作者另一个数据库 Skill 生成的文件，含数据库密码。不用那个 Skill 就碰不到这条规则 |
| `auth.json` | Agent 等工具的登录凭据。只认 `.codex`、`opencode`、`.composer`、`composer` 目录和 `CODEX_HOME` 指向的目录下的。项目里其他叫 `auth.json` 的放行 |
| `id_rsa`、`id_dsa`、`id_ecdsa`、`id_ed25519`、`id_ecdsa_sk`、`id_ed25519_sk` | SSH 私钥，任何目录。`.pub` 公钥放行 |
| `.pem`、`.key`、`.p8`、`.ppk`，`.ssh` 目录下的文件，`id_` 开头的文件 | 守卫读本机文件开头的 64KB，里面有私钥才拦。只含证书或公钥的放行 |
| `.p12`、`.pfx` | 文件存在就拦 |
| 指向以上文件的软链接 | |

- 文件工具：读、写、编辑、搜索的目标路径，以及 MCP 等其他工具里名称像路径的参数。
- 终端命令：参数、重定向、通配符、`$(...)`、heredoc，以及 `bash -c`、`python3 -c` 等内嵌代码里的文件名。
- Codex 和 OpenCode 的补丁工具：补丁涉及的文件。
- 提示词里用 `@` 引用的文件和附件，Codex 和 Antigravity 除外。

只涉及文件名或元数据的命令放行，如 `ls .env`、`test -f .env`、`chmod 600 .env`、`git status .env`。提交说明等文字里提到 `.env` 也放行。

私钥还有一类例外：只使用、不显示内容的写法放行。对 `.env` 和 `auth.json` 没有这个例外。

- `ssh`、`scp`、`sftp`、`ssh-copy-id`、`autossh` 的 `-i 私钥` 和 `-o IdentityFile=私钥`。
- `ssh-add` 和 `ssh-keygen` 的参数。
- 名字以 `key`、`keyfile`、`key-file` 结尾的选项，如 `curl --key`、`openssl req -key`、`uvicorn --ssl-keyfile`。
- 写在参数、变量或内嵌代码里的 ssh 命令，如 `rsync -e "ssh -i 私钥"`、`GIT_SSH_COMMAND="ssh -i 私钥"`。

把私钥当作被复制的文件仍然拦，如 `scp ~/.ssh/id_rsa host:`。`rsync` 自己的 `-i` 是列出改动，后面跟私钥等于复制它，也拦。

有些写法不显示私钥，但也会被拦：

- 先存进变量，如 `K=~/.ssh/id_rsa; ssh -i "$K" host`。直接把路径写在 `-i` 后面就行。
- `openssl rsa -in`、`openssl pkey -in`，加了 `-noout` 或 `-pubout` 也拦。
- 选项名不以 `key` 结尾的，如 `docker build --secret id=k,src=server.key`、`git config user.signingkey ~/.ssh/id_ed25519`。
- 证书和私钥合在一个 `.pem` 里的，如 `curl --cert 合并.pem`。

## 拦不住什么

- 程序自己打开的文件，如 `python3 app.py` 在内部读 `.env`。
- 运行时才拼出来的路径，如 `a=.en; cat "${a}v"`。
- 递归处理目录时碰到的受保护文件，如 `grep -r`、`cp -r`、`tar`。
- 名字里没有字母的通配符，如 `cat *`，只在 `.ssh` 和存放登录凭据的目录里才拦。
- 放在别处、名字和后缀都看不出来的私钥，如 `deploy/work`。
- 要看内容才能判断的私钥：在远程主机或容器里的，二进制格式的，私钥在 64KB 之后的。`find`、`rg` 按 `*.pem` 这类模式匹配到的子目录文件，以及 `bash -c` 里先 `cd` 再用的相对路径，也认不出。
- 其他工具的登录凭据文件，或放在别的目录下的 `auth.json`。
- 在很大的目录里展开通配符时，守卫看过 5000 个目录项就停，后面的不查。
- 文件名经管道传给 `while read` 循环，或由 `grep` 从列表里筛出再交给 `xargs`。
- 向已打开的终端会话输入的命令。Codex 的 `write_stdin` 不触发钩子，Cursor 的 `WriteShellStdin` 不给出内容。
- 用户直接粘贴进提示词的内容。
- Cursor 的行内补全读取文件，它走另一套事件，守卫没有接。
- OpenCode 的 `run -f` 靠提示词里的文件标记识别。文档没有写这个格式，以后变了就拦不住。

守卫自身出错、缺少 `python3` 或脚本不在时放行，并向标准错误写一行说明。否则一个故障会让所有工具不可用。例外是超时：CodeBuddy 会把超时当成拦截，默认 60 秒。

## 新增 Agent

1. 在 [ldt-secret-guard.py](scripts/ldt-secret-guard.py) 里写一个函数，从该 Agent 的事件 JSON 取出工具名和参数，返回它要求的拒绝格式，再登记到 `HOSTS`。放行时也必须输出 JSON 的，[ldt-secret-guard.sh](scripts/ldt-secret-guard.sh) 里也要加上。
2. 在 [install.py](scripts/install.py) 的 `AGENTS` 登记配置位置、检测依据、事件和安装后的提示。分组布局用 `GroupedHooks`，平铺布局用 `FlatHooks`，独立插件文件用 `PluginFile`。都不合适时，另写一个提供 `scripts` 和 `plan` 的 `Agent` 子类。
3. 在工具包开发仓的 `tests/secret-guard/` 补拦截、放行、非法输入和安装往返的用例。输入字段以该 Agent 实际发来的内容为准。

## 测试

测试只在工具包开发仓里，不随包发布。在开发仓根目录运行。

```sh
python3 -B -m unittest discover -s tests/secret-guard
```

守卫用例起子进程运行包装脚本，安装器用例使用临时 HOME，都不碰真实配置。OpenCode 插件用 `node` 运行，没有 `node` 时跳过这几项。
