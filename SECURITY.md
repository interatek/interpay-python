# Política de seguridad

## Reportar una vulnerabilidad

Si encuentras una vulnerabilidad en este SDK o en la API de Inter-Pay,
**no abras un issue público**. Escríbenos a
[support@interatek.com](mailto:support@interatek.com) con el asunto
«Seguridad», e incluye:

- qué componente y qué versión están afectados;
- los pasos para reproducirlo y el impacto que ves;
- cómo contactarte.

Confirmamos la recepción en un máximo de 3 días hábiles y te mantenemos al
tanto hasta resolverlo. Te pedimos no divulgar el problema hasta que esté
corregido.

## Versiones con soporte

Las correcciones de seguridad se publican en la versión más reciente.

## Buenas prácticas

- La llave secreta (`ip_live_…`, `ip_test_…`) va solo en tu servidor, nunca
  en una web, una app móvil ni un repositorio. Si se filtra, revócala en el
  panel y crea otra.
- Entrega los pedidos con el webhook verificado, no con la redirección del
  cliente.
- Instala el SDK solo desde los registros oficiales indicados en la
  [documentación](https://interpay.interatek.com/docs#9-sdk).
