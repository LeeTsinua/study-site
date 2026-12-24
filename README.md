# Leetsinua 一对一辅导（study.leetsinua.cn）

一个面向一对一家教的轻量 Web 应用：

- 学生拍照/上传题目图片，填写可选补充说明
- AI（DeepSeek 视觉模型）识别题目、判断学科/年级/知识点/难度、分析易错点、给出分步解答
- AI 生成 3 道同知识点「举一反三」变式题
- 老师端查看 AI 初稿，逐题修改答案、步骤、分类、变式题和评语，审核通过后发布
- 学生可自助注册，注册后必须由老师审核通过才能登录；老师也可直接创建学生账号
- 老师可上传讲解视频，支持「所有学生可见」或「关联某道题、仅该学生可见」
- 学生可在「老师讲解视频」区播放视频，关联视频也会出现在题目详情里
- 老师可创建学生账号、重置密码；学生可自行修改密码
- 数据自托管：Python 标准库 + SQLite + 本地图片/视频目录

## 技术结构

```text
study-site/
├── .github/workflows/ci.yml  # GitHub Actions 语法检查
├── deploy.sh                 # root 部署脚本（systemd + Nginx + Let's Encrypt）
├── LICENSE                   # MIT License
├── README.md
├── docs/                     # 界面预览截图
├── server/
│   ├── app.py                # Python 标准库 HTTP 服务 + AI 后台任务
│   └── manage.py             # 建老师、改密码、查看账号等管理命令
├── pages/                    # 登录、注册、学生端、老师端、隐私、404
├── static/
│   ├── css/site.css
│   ├── js/common.js
│   ├── js/login.js
│   ├── js/register.js
│   ├── js/student.js
│   ├── js/teacher.js
│   └── vendor/katex/         # 本地 KaTeX，公式离线渲染
└── .gitignore
```

运行时不需要 Node、Docker 或第三方 Python 包。需要系统提供：

- Python 3（标准库）
- systemd
- Nginx
- certbot（首次部署自动申请证书）
- openssl（部署前检查已有证书）

AI 调用走 OpenAI 兼容的 DeepSeek 接口，默认模型是 `deepseek-flash`。**当前实测 `deepseek-flash` 支持图片输入，`deepseek-v4-pro` 不接受图片，请勿把 `AI_MODEL` 改成 `deepseek-v4-pro` 做图片识别。**

## 界面预览

学生查看老师已发布的解答：

![学生题目详情](docs/preview-student.png)

老师审核 AI 初稿：

![老师审核题目](docs/preview-teacher.png)

学生自助注册（提交后等待老师审核）：

![学生注册页面](docs/preview-register.png)

老师审核注册申请、管理学生：

![老师审核注册申请](docs/preview-registration-review.png)

老师上传讲解视频，学生在线播放：

![讲解视频播放](docs/preview-video.png)

> 截图中的学生、注册申请和视频标题均为示例或测试数据，不包含真实学生信息。

## 部署（需要 root）

部署前确认：

1. `study.leetsinua.cn` 的 DNS 已指向这台服务器
2. 服务器 80 和 443 端口可从公网访问
3. 服务器上已有 `nginx`、`certbot`、`systemd`
4. 有可用的 DeepSeek API Key

首次部署（**需要提供 DeepSeek API Key**）：

```bash
cd study-site
sudo DEEPSEEK_API_KEY='sk-...' bash deploy.sh
```

已经部署过之后，如果 `/etc/study-web/app.env` 仍在，后续更新可以直接执行：

```bash
cd study-site
sudo bash deploy.sh
```

脚本会：

1. 把程序安装到 `/opt/study-web`
2. 创建数据目录 `/var/lib/study-web`（SQLite + 上传图片 + 讲解视频）
3. 生成 `/etc/study-web/app.env`（权限 640）
4. 自动创建首个老师账号（默认随机用户名 `tutor_xxxxxx`，也可通过 `TEACHER_USERNAME` 指定），**在脚本末尾打印初始密码**
5. 安装并启动 `study-web.service`（监听 `127.0.0.1:3091`）
6. 校验/申请/复用 `study.leetsinua.cn` 的 Let's Encrypt 证书
7. 写入 `/etc/nginx/sites-available/study.leetsinua.cn.conf`，反向代理到 3091
8. 做一次 `https://study.leetsinua.cn/api/health` 健康检查

首次部署结束会看到类似输出：

```text
============================================================
站点已部署：https://study.leetsinua.cn
老师账号：tutor_ab12cd
初始密码：xxxxxxxxxxxxxx
请首次登录后立即修改密码。
AI 模型：deepseek-flash
数据目录：/var/lib/study-web
============================================================
```

请把初始密码保存在安全的地方，并在登录后到右上角「修改密码」修改。

以后修改代码或升级功能时，重新执行 `sudo bash deploy.sh` 即可。脚本会更新程序和 Nginx 配置，但保留 `/var/lib/study-web` 里的数据库、学生账号和视频；数据库新增字段和表会在服务启动时自动迁移。

### 如果错过初始密码

先查看账号名，再重置密码：

```bash
sudo /usr/bin/python3 /opt/study-web/manage.py list-users
sudo /usr/bin/python3 /opt/study-web/manage.py set-password <老师用户名>
```

`manage.py` 会读取 `/etc/study-web/app.env`，并自动降权到 `www-data` 执行。

### 学生账号

公开注册入口是 `/register`，登录页底部也有「申请注册」链接。学生填写用户名、显示名称、密码和给老师的备注后，状态为「待审核」：

- 审核通过前无法登录
- 老师登录后进入「学生管理」，在「注册申请」卡片里点「通过」或「拒绝」
- 通过后学生即可登录；拒绝后该账号不可用

除了学生自助注册，老师也可以直接在「学生管理」中创建学生账号：

- 输入用户名、显示名称创建学生账号
- 密码留空则自动生成，并在弹窗中显示一次
- 学生忘记密码时点击「重置密码」，拿到新密码后交给学生

学生登录后可以拍照/选图、查看审核结果、修改自己的密码。

### 讲解视频

老师登录后进入「讲解视频」：

- 上传 MP4（H.264）、WebM 或 MOV，单个视频不超过 300MB
- 填写标题和说明
- 可选择「不关联（所有学生可见）」或关联到自己名下某一道题
- 关联到题目后，视频只有该题目的学生可见，也会出现在题目详情的「老师讲解视频」里
- 老师可以播放检查或删除视频；视频支持 Range 分段加载，播放时可以拖动进度

学生端在「老师讲解视频」区域可以看到老师上传的通用视频和自己题目关联的视频。

## AI 配置

首次部署时，通过环境变量 `DEEPSEEK_API_KEY` 提供 Key；脚本会写入 `/etc/study-web/app.env`。**Key 不会打印到终端或日志。**

使用独立 Key（推荐生产环境为本站单独申请 Key）：

```bash
cd study-site
sudo DEEPSEEK_API_KEY='sk-...' bash deploy.sh
```

或者部署后编辑：

```bash
sudo editor /etc/study-web/app.env
sudo systemctl restart study-web
```

修改 Key 后，重建环境变量/配置：

```bash
cd study-site
sudo RECONFIGURE_AI=1 DEEPSEEK_API_KEY='sk-...' bash deploy.sh
```

`/etc/study-web/app.env` 已存在时会保留原有 Key；只有设置 `RECONFIGURE_AI=1` 才会重新写入。

## 日常运维

```bash
# 服务状态
sudo systemctl status study-web --no-pager

# 实时日志
sudo journalctl -u study-web -f

# 健康检查
curl -fsS https://study.leetsinua.cn/api/health

# 查看账号
sudo /usr/bin/python3 /opt/study-web/manage.py list-users

# 查看题目
sudo /usr/bin/python3 /opt/study-web/manage.py list-submissions pending

# 重置任意账号密码
sudo /usr/bin/python3 /opt/study-web/manage.py set-password <用户名>

# 修改账号登录用户名（会注销该账号已有会话）
sudo /usr/bin/python3 /opt/study-web/manage.py rename-user <旧用户名> <新用户名>
```

## 备份

需要备份三部分：

- `/var/lib/study-web/app.db`（账号、题目、审核内容）
- `/var/lib/study-web/uploads/`（学生题目原图）
- `/var/lib/study-web/videos/`（老师讲解视频）

例如：

```bash
sudo tar -czf /root/study-web-backup-$(date +%F).tar.gz \
  /var/lib/study-web/app.db /var/lib/study-web/uploads /var/lib/study-web/videos
```

## 设计说明与限制

- AI 结果只作为**老师审核前的初稿**。界面默认要求学生提交后经过老师发布才能看到解答，避免错误 AI 答案直接暴露。
- 学生上传的图片在磁盘上只通过需要登录的接口访问；学生只能看到自己的题目，老师只能看到自己学生的题目。
- 学生自助注册不等于直接开通账号：注册申请必须老师审核通过；注册接口有 IP 限流，并仍然需要老师逐一确认。
- 视频文件也只通过需要登录的接口访问。通用视频对所有该老师名下的学生开放，关联某道题的视频只对该题目的学生开放。
- 学生端不会展示 AI 的 `uncertainty`（不确定之处）字段，该字段只给老师参考。
- 目前是一个老师 + 多个学生的模型，有公开注册但需老师审核；没有邮件验证码、批量导入、家长端和删除题目/学生的页面入口。
- 图片在前端会压缩到最长边 1600px 的 JPEG 后上传；服务端限制单张 8MB。
- 单个讲解视频服务端限制 300MB，Nginx 上传入口限制 512MB；请尽量上传 MP4（H.264）以兼容更多浏览器。
- AI 生成数学题可能出现计算或表述错误，老师应逐题核对；也请根据实际需要配置调用额度。
- 页面不索引（`robots.txt` + `X-Robots-Tag`），并设置了 CSP、X-Frame-Options、Referrer-Policy 等响应头。
- 学生照片属于个人信息，请遵守适用的隐私和未成年人保护要求。隐私说明模板在 `/privacy`，上线前可按实际运营主体修改。

## 回滚

停用站点但保留文件：

```bash
sudo systemctl disable --now study-web
sudo rm -f /etc/nginx/sites-enabled/study.leetsinua.cn.conf
sudo nginx -t && sudo systemctl reload nginx
```

彻底卸载（**会删除数据**，删除前先备份）：

```bash
sudo systemctl disable --now study-web
sudo rm -f /etc/systemd/system/study-web.service
sudo systemctl daemon-reload
sudo rm -f /etc/nginx/sites-enabled/study.leetsinua.cn.conf
sudo rm -f /etc/nginx/sites-available/study.leetsinua.cn.conf
sudo nginx -t && sudo systemctl reload nginx
sudo rm -rf /opt/study-web /etc/study-web /var/lib/study-web
```

证书可以保留给其他子域名使用，或执行：

```bash
sudo certbot delete --cert-name study.leetsinua.cn
```

## 已验证内容

开发阶段已在本地用真实 DeepSeek 调用跑通：

- 老师/学生登录、角色隔离、来源校验、登录失败限流
- 学生通过浏览器上传图片（前端压缩 → 服务端保存 → AI 队列）
- AI 返回结构化识别、分类、解答和 3 道变式题
- 老师审核页修改评语并发布
- 学生刷新后看到已发布解答
- 学生自助注册、待审核登录拦截、老师通过/拒绝注册申请（API 与界面）
- 老师上传讲解视频（通用视频、关联题目视频）、删除、分角色可见性
- 视频 Range 分段加载、浏览器 `<video>` 播放
- 老师端创建学生、生成/重置密码的界面流程
- LaTeX 公式的 KaTeX 渲染
- 图片访问权限、未登录访问拒绝、HEAD 请求
- 桌面端与 390px 手机宽度下无横向溢出
- 浏览器端无异常报错（CSP/脚本加载正常；待审核登录的 403 为预期响应）

## License

本项目使用 [MIT License](LICENSE)。

`static/vendor/katex/` 下的 KaTeX 资源遵循其自带的 MIT 许可证。
