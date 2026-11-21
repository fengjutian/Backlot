"""项目包。

每个项目是 ``h3/projects/<name>.py``，模块里暴露一个 :class:`h3.project.Project`。
这里只放项目文件，**不放逻辑**——逻辑全在 :mod:`h3.project` 和
:mod:`h3.project_runner` 里。

用 Python 模块而不是 JSON，是为了能在项目文件里写清楚每一镜的设计意图
（为什么用这个机位、为什么这一镜要拉长）—— 那些注释比参数本身更值钱。
"""
