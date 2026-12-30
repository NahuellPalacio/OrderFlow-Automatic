"""Sensibilidad matemática con operaciones hipotéticas de +20 y -10 USD netos.

No consume datos de mercado ni estima la probabilidad del agente. Enumera
estados de saldo hasta tocar una barrera o agotar una cantidad fija de intentos.
"""
from collections import defaultdict
from math import prod
from motor import OBJETIVOS,PREMIOS


def barreras(objetivo,p,operaciones):
    if not 0 <= p <= 1 or operaciones < 0 or objetivo <= 0:
        raise ValueError("Parámetros inválidos")
    activos = {0:1.0}
    aprobada = fallida = 0.
    for _ in range(operaciones):
        nuevos = defaultdict(float)
        for saldo,masa in activos.items():
            if saldo+20 >= objetivo:
                aprobada += masa*p
            else:
                nuevos[saldo+20] += masa*p
            if saldo-10 <= -250:
                fallida += masa*(1-p)
            else:
                nuevos[saldo-10] += masa*(1-p)
        activos = nuevos
    return aprobada,fallida,sum(activos.values())


def porcentaje(x):
    if 0 < x < 0.00001:
        return "<0.001%"
    if 0.99999 < x < 1:
        return ">99.999%"
    return f"{x:.3%}"


def tabla():
    print("EJERCICIO HIPOTÉTICO  |  Cada acierto suma USD 20 y cada fallo resta USD 10 netos.")
    print("Sin gaps, rachas persistentes ni filtros internos. Probabilidades supuestas y constantes.")
    print("La última columna multiplica las cinco probabilidades independientes de aprobación.")
    print("Este cálculo NO predice resultados de un modelo ni de una cuenta.\n")
    print("Operaciones/día   Acierto      N1       N2       N3       N4       N5    Las cinco")
    for frecuencia in (2,3,5):
        for tasa in (.4,.5,.6):
            ps = [barreras(int(obj),tasa,30*frecuencia)[0] for obj in OBJETIVOS]
            print(f"{frecuencia:>10} {tasa:>14.0%}  "+" ".join(f"{porcentaje(x):>8}" for x in ps)+f"  {porcentaje(prod(ps)):>12}")
    print("\nDecisión después del nivel 4")
    print(f"El valor esperado bruto de seguir iguala el cobro cuando p = {PREMIOS[3]/PREMIOS[4]:.2%}.")
    print("p es la probabilidad condicional de completar el nivel 5, no la tasa de acierto por operación.")
    print("No incluye costos externos, tiempo, riesgo de cobro ni preferencias personales.")


if __name__=="__main__":
    tabla()
