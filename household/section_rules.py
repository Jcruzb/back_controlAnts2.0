"""Sección del súper de un producto, por palabras clave. Sin Django.

`SECTIONS` es contrato con el frontend, que ordena la lista de la compra por él:
no cambies nombres ni orden sin cambiarlo allí. `section_for(nombre)` devuelve
siempre una de ellas («Otros» si no sabe). «Otros» es solo el valor de la regla:
no se guarda en `Product.aisle` (queda vacío), para que una mejora de este
diccionario pueda clasificar más adelante lo que hoy no reconoce.

Pruebas: python3 -m unittest household.test_section_rules
"""
from .naming_rules import plain_words, stem

SECTIONS = ["Fruta y verdura", "Panadería", "Carne y pescado", "Charcutería y quesos", "Lácteos y huevos",
            "Despensa", "Bebidas", "Congelados", "Limpieza", "Higiene", "Bebé", "Mascotas", "Otros"]
STOP = {"de", "del", "la", "las", "el", "los", "con", "sin", "y", "e", "en", "al", "a", "para", "por"}

# 1. Palabras que mandan estén donde estén: «Fresas congeladas», «Toallitas bebé», «Comida gato».
ANYWHERE = {
    "Mascotas": "gato perro mascota pienso felino canino whiskas friskies pedigree purina",
    "Bebé": "bebe pañal potito papilla biberon chupete tetina dodot huggies blevit nutriben infantil",
    "Congelados": "congelado congelada ultracongelado helado hielo prefrita prefrito",
}
# 2. Parejas de palabras que cambian el sentido de la primera: «Tomate frito» no es fruta.
PHRASES = {
    "Higiene": "papel higienico|pasta diente|pasta dental|hilo dental|leche corporal|agua oxigenada|gel ducha|"
               "gel baño|crema mano|crema solar|crema hidratante|crema facial|crema corporal|protector solar|oral b",
    "Limpieza": "papel cocina|papel aluminio|papel horno|papel film|bolsa basura|rollo cocina|pastilla lavavajilla|"
                "sal lavavajilla|toallita limpieza|toallita limpiadora|toallita desinfectante|toallita multiuso|"
                "don limpio|gel wc|capsula detergente|capsula lavadora|capsula lavavajilla",
    "Despensa": "pan rallado|tomate frito|tomate triturado|leche condensada|leche coco|patata frita|"
                "fruto seco|fruta seca|aceite oliva|aceite girasol|cola cao|kit kat|sardina lata|lata sardina|"
                "lata atun|lata mejillon|lata berberecho",
    "Lácteos y huevos": "bebida avena|bebida soja|bebida almendra|bebida arroz|bebida vegetal|bebida alpro|"
                        "bebida oatly|bebida vivesoy|bebida avellana|bebida coco",
    "Charcutería y quesos": "pechuga pavo|jamon york|jamon serrano|jamon cocido",
    "Carne y pescado": "atun fresco|bonito fresco|lomo atun",
    "Bebidas": "red bull|san miguel|te frio",
    "Bebé": "leche continuacion|leche crecimiento|leche inicio",
    "Mascotas": "royal canin",
    "Otros": "papel regalo",
}
# Pescado en conserva («Sardinas en lata», «Mejillones en escabeche») va con las latas, no con el fresco.
CANNED = "lata conserva escabeche aceite tomate"
# 3. Si no, decide la primera palabra del nombre que se reconozca: «Pan de leche» es pan.
WORDS = {
    "Fruta y verdura": "gazpacho salmorejo guisante fruta verdura hortaliza manzana platano banana naranja mandarina clementina limon lima pera "
                       "uva fresa fresón arandano frambuesa mora melon sandia kiwi piña mango aguacate melocoton "
                       "nectarina albaricoque cereza ciruela granada higo pomelo papaya coco tomate lechuga cebolla "
                       "cebollino cebolleta ajo patata zanahoria pepino pimiento calabacin calabaza berenjena brocoli "
                       "coliflor col repollo espinaca acelga judia champiñon seta puerro apio rucula canonigo ensalada "
                       "perejil cilantro albahaca jengibre esparrago remolacha rabano boniato batata endivia alcachofa",
    "Panadería": "pan barra baguette chapata hogaza panecillo mollete picos colines regaña biscote tostada bolleria "
                 "croissant cruasan magdalena bizcocho donut napolitana palmera rosquilla empanada brioche panettone "
                 "roscon ensaimada bollo bimbo",
    "Carne y pescado": "carne pollo ternera cerdo vacuno cordero conejo filete pechuga chuleta costilla hamburguesa "
                       "albondiga lomo solomillo muslo alita picada pescado salmon merluza bacalao dorada lubina "
                       "trucha boqueron sardina gamba langostino mejillon calamar sepia pulpo",
    "Charcutería y quesos": "queso cuña semicurado curado mozzarella philadelphia parmesano emmental gouda rulo "
                            "manchego brie camembert roquefort cheddar feta burrata requeson "
                            "jamon chorizo salchichon fuet pavo mortadela bacon beicon panceta salami lacon cecina "
                            "chopped longaniza butifarra chistorra salchicha morcilla sobrasada pate fiambre embutido "
                            "campofrio",
    "Lácteos y huevos": "leche huevo yogur kefir mantequilla margarina nata natillas flan cuajada batido vivesoy "
                        "alpro oatly actimel danone activia danonino puleva pascual kaiku",
    "Despensa": "arroz pasta macarron espagueti fideo tallarin lenteja garbanzo alubia legumbre harina azucar sal "
                "aceite vinagre especia pimienta pimenton oregano canela comino curry salsa mayonesa ketchup mostaza "
                "atun conserva lata aceituna encurtido pepinillo caldo sopa pure cafe te infusion manzanilla cacao "
                "colacao nesquik chocolate choco bombon galleta digestive cereal muesli avena copos mermelada miel "
                "nocilla nutella fruto nuez nueces almendra anacardo pistacho cacahuete pipa ruffles chips snack "
                "levadura maicena gelatina cuscus quinoa chicle caramelo gominola golosina turron polvoron mazapan "
                "oreo nescafe nespresso capsula pringles lays doritos kinder milka fontaneda cuetara gullon barilla "
                "heinz tortitas bicarbonato maiz hummus guacamole",
    "Bebidas": "agua zumo refresco cola coca cocacola fanta sprite pepsi tonica gaseosa cerveza vino cava sidra "
               "vermut ginebra ron whisky licor bebida isotonica aquarius nestea horchata mosto tinto sangria "
               "limonada kombucha mahou heineken estrella redbull monster",
    "Congelados": "pizza croqueta nuggets empanadilla tequeños fingers varitas lasaña findus pescanova",
    "Limpieza": "detergente suavizante lejia lavavajillas fregasuelos friegasuelos limpiador limpiacristales "
                "amoniaco estropajo bayeta fregona mocho escoba recogedor basura servilleta ambientador insecticida "
                "quitagrasas desengrasante antical multiusos guante trapo fairy mistol kh7 ariel skip sanytol "
                "finish somat vernel mimosin norit cillit",
    "Higiene": "champu gel jabon desodorante colonia cepillo dentifrico enjuague colutorio compresa tampon salvaslip "
               "maquinilla cuchilla afeitar algodon bastoncillo pañuelo tisu kleenex toallita acondicionador "
               "mascarilla laca gomina tinte preservativo tirita esponja locion papel colgate signal sensodyne "
               "listerine nivea dove sanex pantene gillette evax ausonia tampax rexona axe scottex colhogar",
}


def key(word):
    return stem("".join(plain_words(word)))


BY_WORD = {key(word): section for section, words in WORDS.items() for word in words.split()}
EVERYWHERE = {key(word): section for section, words in ANYWHERE.items() for word in words.split()}
BY_PHRASE = {tuple(key(word) for word in phrase.split()): section
             for section, phrases in PHRASES.items() for phrase in phrases.split("|")}
IN_A_CAN = {key(word) for word in CANNED.split()}


def section_for(name):
    words = [stem(word) for word in plain_words(name) if word not in STOP]
    for word in words:
        if word in EVERYWHERE:
            return EVERYWHERE[word]
    for pair in zip(words, words[1:]):
        if pair in BY_PHRASE:
            return BY_PHRASE[pair]
    for word in words:
        if word in BY_WORD:
            section = BY_WORD[word]
            return "Despensa" if section == "Carne y pescado" and IN_A_CAN & set(words) else section
    return "Otros"
