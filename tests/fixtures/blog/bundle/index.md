---
date: 2026-12-10
title: 'When ] closes a bracket'
description: 'Literal *stars* and [notes](example.txt)'
slug: custom
---

[Asset]({{< asset "example.txt" >}})

{{< include-text "example.txt" >}}

[Code]({{% asset "a)+&b.txt" %}}) [C++]({{% ref "/blog/oldest" %}})

```sh
{{< include-text "a)+&b.txt" >}}
```
