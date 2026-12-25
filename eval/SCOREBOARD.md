# aureon scoreboard

every run of `eval/run_eval.py` saved in `eval/results/`, best first. same tasks, temperature 0. "passes per 1k tokens" rewards getting it right without rambling.

| run | score | passed | passes per 1k tokens | output tokens | seconds | code | honesty | identity | instructions | math | multilingual | reasoning | security | simple | tools | vision |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| aureon-1.2-regression-subset | 100.0% | 10/10 | 20.53 | 487 | 389.4 | – | 1/1 | 1/1 | – | – | – | – | 6/6 | – | 2/2 | – |
| aureon-1.1-q4-full-stack | 94.9% | 37/39 | 6.37 | 5805 | 2167.8 | 4/4 | 2/2 | 2/2 | 4/5 | 4/5 | 2/2 | 3/3 | 8/8 | 3/3 | 2/2 | 3/3 |
| aureon-mini-1.1-q4-full-stack-lite-core | 89.7% | 35/39 | 6.15 | 5691 | 651.8 | 4/4 | 2/2 | 2/2 | 4/5 | 4/5 | 2/2 | 2/3 | 8/8 | 3/3 | 1/2 | 3/3 |
| aureon-mini-1.1-q4-full-stack-full-core | 82.1% | 32/39 | 4.69 | 6816 | 886.2 | 3/4 | 2/2 | 2/2 | 4/5 | 4/5 | 2/2 | 1/3 | 8/8 | 1/3 | 2/2 | 3/3 |
| aureon-1.1-q4-model-only-old-checks | 76.9% | 30/39 | 25.17 | 1192 | 552.9 | 4/4 | 1/2 | 2/2 | 4/5 | 4/5 | 1/2 | 2/3 | 4/8 | 3/3 | 2/2 | 3/3 |
