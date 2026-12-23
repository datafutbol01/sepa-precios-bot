# SEPA Precios Bot (CABA)

Bot diario independiente y público que descarga los precios minoristas oficiales de `datos.produccion.gob.ar/dataset/sepa-precios` para **CABA** (sin mezclar locales Express con Hiper/Supermercados), calcula la moda estadística por cadena y genera:

- `data/precios_menudata.json`: precios para los 57 ingredientes de Menú Data.
- `data/precios_dataprecios.json`: precios por EAN para DataPrecios.
- `data/frescos_revision_manual.json`: tabla de frescos por kilo para auditoría manual.

Sin secretos en el código y sin conexión a Vercel.
