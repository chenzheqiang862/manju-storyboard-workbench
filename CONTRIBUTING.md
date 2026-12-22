# Contributing / 参与贡献

谢谢你试用漫剧分镜工作台！欢迎 bug 反馈、使用案例、文档改进与代码贡献。

## 反馈 / Feedback

在 [Issues](https://github.com/chenzheqiang862/manju-storyboard-workbench/issues) 中提供：

- 操作系统、Python 版本和使用的提交或版本；OS, Python version and app revision.
- 可复现步骤、预期结果和实际结果；reproduction, expected and actual behavior.
- 脱敏后的最小示例；a minimal anonymized example.

请勿上传真实 API 密钥、私有剧本或工作数据库。Never post API keys, private scripts or working databases. If reporting an issue that may expose secrets or private data, avoid posting exploit details publicly.

## 开发 / Development

1. Fork the repository and create a focused branch.
2. Keep changes narrowly scoped; preserve confirmed dialogue, locks and existing project data.
3. Add a regression test for behavioral changes when practical.
4. Run `python -m unittest discover -s tests -v` from the repository root.
5. Open a pull request describing the problem, change, test results and any known limitations.

如有真实的短剧制作使用案例，也欢迎分享脱敏后的工作流程和改进建议。
