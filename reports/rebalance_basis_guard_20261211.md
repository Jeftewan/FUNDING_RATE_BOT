# Guarda de basis del rebalanceo spot→margen — 20261211

Motivo: BULLA #67/#68 rebalancearon con basis perp/spot +8.6 % y +15.9 % en una mecha (−20 y −59 USD). Candidatos `p_prod` > 0 en 25 tokens solo-Alpha, velas 1m, nocional 1,000 USD. Base de cada fila = R2 60 % sin guarda del mismo leverage. Criterio fijado antes de correr: Δ media con IC 95 % por bloques símbolo × semana > 0, Δp5 ≥ −0.25 pp, mejor en ≥ 80 % de los trimestres.

| política | n | media | p5 | eventos SL % | rebal. | Δ media [IC 95 %] | Δp5 | trim. | pasa |
|---|---|---|---|---|---|---|---|---|---|
| R2 1x rebalanceo 60 % (prod) | 33101 | +2.004 | +0.00 | 1.2 | 0.75 | — | — | — | base |
| R2 1x 60 % + guarda basis ≤ 1 % (forzar ≥ 85 %) | 33101 | +2.015 | +0.00 | 1.5 | 0.74 | +0.011 [-0.005, +0.033] | +0.00 | 4/5 | no |
| R2 1x 60 % + guarda basis ≤ 2 % (forzar ≥ 85 %) | 33101 | +2.013 | +0.00 | 1.5 | 0.74 | +0.010 [-0.007, +0.032] | +0.00 | 4/5 | no |
| R2 1x 60 % + guarda basis ≤ 4 % (forzar ≥ 85 %) | 33101 | +2.013 | +0.00 | 1.2 | 0.75 | +0.010 [+0.001, +0.024] | +0.00 | 3/5 | no |
| R2 2x rebalanceo 60 % (prod) | 33101 | +1.968 | +0.00 | 4.9 | 1.69 | — | — | — | base |
| R2 2x 60 % + guarda basis ≤ 1 % (forzar ≥ 85 %) | 33101 | +1.937 | +0.00 | 5.3 | 1.66 | -0.031 [-0.068, -0.002] | +0.00 | 2/5 | no |
| R2 2x 60 % + guarda basis ≤ 2 % (forzar ≥ 85 %) | 33101 | +1.949 | +0.00 | 4.9 | 1.68 | -0.019 [-0.040, -0.003] | +0.00 | 2/5 | no |
| R2 2x 60 % + guarda basis ≤ 4 % (forzar ≥ 85 %) | 33101 | +1.967 | +0.00 | 4.9 | 1.68 | -0.001 [-0.002, +0.001] | +0.00 | 2/5 | no |
