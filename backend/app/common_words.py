"""Palabras corrientes en inglés y español, para no tomarlas por nombres propios.

Lista escrita a mano: cubre lo habitual en títulos de canciones. Las formas en
plural, ``-ed``, ``-ing`` y los femeninos se deducen en ``is_common``.
"""

from __future__ import annotations

_ENGLISH = """
a able about above accept across act action active add admit adventure affair afraid after afternoon
again against age agent ago agree ahead aim air alive all allow almost alone along already also
although always am among amount an ancient and angel anger angle angry animal answer any anyone
anything apart appear apple approach are area arm armor army around arrive arrow art as ash ask
asleep at attack attention aurora autumn avenue awake away awesome
baby back bad bag balance ball band bang bank bar base basic bass bat bath battle bay be beach bear
beast beat beautiful beauty became because become bed bee been before beg began begin behind being
believe bell belong below beneath beside best bet better between beyond big bike bill bird birth bit
bite bitter black blade blame blank blast blaze bleed bless blind block blood bloom blossom blow
blue board boat body boil bold bomb bond bone book boom boot border born borrow boss both bother
bottle bottom bound bow bowl box boy brain branch brand brave bread break breath breathe breeze
brick bridge brief bright bring broad broke broken brother brought brown brush bubble bud build
built bullet bunch burn burst bury bus business busy but butter butterfly button buy by bye
cage cake call calm came camp can candle candy cannot cap capital captain car card care career carry
case cash cast castle cat catch cause cave cell center central century certain chain chair challenge
champion chance change chaos chapter character charge charm chart chase cheap check cheer cherry
chest chicken chief child children choice choose chorus christmas church circle city claim clap
class classic clean clear clever cliff climb clock close cloth cloud club clue coast coat code coffee
coin cold collect collection college color colour column come comfort comic command comment common
company compare complete concert condition connect consider contain content contest continue control
cook cool copy core corner correct cost cotton could count counter country couple courage course
court cousin cover cow crack craft crash crazy cream create creature credit creek crew crime cross
crowd crown cruel crush cry crystal cube culture cup cure curious current curse curtain curve custom
cut cute cycle
dad daily damage damn dance danger dare dark darkness data date daughter dawn day dead deaf deal
dear death debt decade decide deck declare deep deer defeat defend degree delay deliver demand demon
deny depend depth describe desert design desire desk despair destiny destroy detail develop devil
diamond did die diet differ different difficult dig dim dinner direct dirt dirty disc discover dish
distance distant dive divide do doctor dog doll dollar done door dot double doubt down dozen draft
drag dragon drama draw drawn dread dream dress drew drift drink drip drive driver drop drove drown
drug drum drunk dry duck due dull during dusk dust duty dying
each eager eagle ear earl early earn earth ease east easy eat echo eclipse edge edit education effect
effort egg eight either elder electric element elephant eleven else embrace emotion empire empty
enable end endless enemy energy engine enjoy enough enter entire entry envy equal escape essay even
evening event ever every everyone everything evil exact exam example except exchange excite exist exit
expand expect expert explain explode explore express extra extreme eye
fable face fact fade fail faint fair fairy faith fake fall false fame familiar family famous fan
fancy fantasy far fare farm fashion fast fat fate father fault favor favorite fear feast feather
feature fed fee feed feel feeling feet fell fellow felt female fence festival fever few field fierce
fifteen fifty fight figure file fill film final find fine finger finish fire firm first fish fist fit
five fix flag flame flash flat flavor flee flesh flew flight float flock flood floor flour flow
flower flown fly foam focus fog fold folk follow food fool foot for force foreign forest forever
forget forgive forgot fork form formal former fort fortune forty forward fought found fountain four
fox fragile frame free freedom freeze fresh friday friend fright frog from front frost frozen fruit
fuel full fun funeral funk funky funny fur fury further fuse future
gain galaxy game gang gap garage garden gas gate gather gave gaze gear gem general generation gentle
get ghost giant gift girl give given glad glance glass gleam glide glitter globe gloom glory glow glue
go goal goat god goddess gold golden gone good goodbye got govern gown grab grace grade grain grand
grant grape graph grasp grass grave gravity gray great greed green greet grew grey grid grief grill
grim grin grind grip groan groom ground group grow grown growth guard guess guest guide guilt guitar
gulf gum gun gut guy
habit had hail hair half hall halt hammer hand handle handsome hang happen happy harbor hard hardly
harm harmony harsh harvest has haste hat hatch hate haunt have haven hawk hay hazard he head heal
health heap hear heard heart heat heaven heavy hedge heel height held hell hello helm help hen her
herb herd here hero hers hey hid hidden hide high highway hike hill him hint hip hire his history hit
hive ho hoist hold hole holiday hollow holy home honest honey honor hood hook hop hope horizon horn
horror horse hospital host hot hotel hound hour house hover how howl huge hum human humble humor
hundred hung hunger hungry hunt hurry hurt husband hush hut hymn
ice icon idea ideal idle idol if ignite ignore ill image imagine impact impossible improve in inch
include income increase indeed index indie infinite infinity influence inform inner innocent input
insane insect inside insist inspire instant instead insult intend interest interview into invade
invent invisible invite iron island isle issue it item its itself ivory ivy
jacket jade jail jam jar jaw jazz jealous jeans jelly jet jewel job join joke journal journey joy
judge juice jump june jungle junior junk jury just justice
keen keep kept kettle key kick kid kill kind king kingdom kiss kit kitchen kite kitten knee kneel
knew knife knight knit knock knot know knowledge known
lab label labor lace lack ladder lady lag laid lain lake lamb lame lamp land lane language lantern
lap large laser lash last late lately later latter laugh launch law lawn lay layer lazy lead leader
leaf league leak lean leap learn least leather leave led left leg legacy legal legend leisure lemon
lend length lens less lesson let letter level liberty library lick lid lie life lift light like limb
lime limit line linen link lion lip liquid list listen lit little live liver living lizard load loaf
loan lobby local lock lodge loft log logic lone lonely long look loom loop loose lord lose loss lost
lot lotus loud lounge love lovely lover low loyal luck lucky luggage lullaby lump lunar lunch lung
lure lurk lush lust luxury lying
machine mad made magic magnet maid mail main maintain major make male mall man manage mankind manner
many map marble march margin marine mark market marriage marry marsh mask mass mast master mat match
mate material math matter mature may maybe mayor maze me meadow meal mean meant measure meat mechanic
medal media medicine medium meet melody melt member memory men mend mental mention menu mercy mere
merge merit merry mesh mess message met metal meter method middle midnight might mighty mild mile
milk mill mind mine miner minor mint minute miracle mirror mischief miss mist mistake mix moan mob
mobile mock mode model modern modest moist mole mom moment monday money monitor monk monkey monster
month mood moon moral more morning mortal moss most moth mother motion motive motor mount mountain
mouse mouth move movie much mud mule multiple murder muscle museum mushroom music must mute mutual my
myself mystery myth
nail naive naked name narrow nasty nation native natural nature naughty naval navy near nearly neat
neck need needle negative neglect neighbor neither neon nephew nerve nest net network neutral never
new news next nice niece night nightmare nine ninja no noble nobody nod noise noisy nomad none noon
nor normal north nose not note nothing notice novel now nowhere nuclear numb number nurse nut
oak oath obey object oblige observe obtain obvious occasion occupy occur ocean odd odds of off offend
offer office officer often oh oil okay old olive omen omit on once one onion only onset onto open
opera opinion oppose opposite option or orange orbit orchard orchestra order ordinary organ origin
original orphan other ought ounce our ours out outcome outdoor outer outfit outlaw outline outlook
output outrage outside oval oven over overcome owe owl own owner oxygen oyster
pace pack pad paddle page paid pail pain paint pair palace pale palm pan panel panic pants paper
parade paradise parallel parcel pardon parent park parrot part partner party pass passage passion
past paste pasture pat patch path patient patrol pattern pause pave paw pay pea peace peach peak pear
pearl peasant pebble peculiar pedal peel peer pen penalty pencil penny people pepper per perch
perfect perform perfume perhaps peril period perish permit person pest pet petal phantom phase phone
photo phrase physical piano pick picnic picture pie piece pier pierce pig pigeon pile pill pillar
pillow pilot pin pinch pine pink pioneer pipe pirate pistol pit pitch pity pixel place plague plain
plan plane planet plank plant plaster plastic plate platform play player plea please pleasure pledge
plenty plot plough pluck plug plum plumb plume plump plunge plus pocket poem poet poetry point poison
poke polar pole police policy polish polite poll pond pony pool poor pop poppy popular porch pork
port portion portrait pose position positive possess possible post pot potato pouch pound pour poverty
powder power practice praise prank pray prayer preach precious prefer prepare presence present
preserve press pretend pretty prevail prevent previous prey price pride priest primary prime prince
princess principle print prior prison private prize probe problem proceed process produce product
profess profile profit program progress project promise promote prompt proof proper property prophet
propose prosper protect protest proud prove provide province public pudding puddle puff pull pulse
pump pumpkin punch pupil puppet puppy pure purple purpose purse pursue push put puzzle pyramid
quack quaint quake quality quantity quarrel quarter queen queer quell quench query quest question
queue quick quiet quill quilt quit quite quiver quiz quota quote
rabbit race rack radar radiant radio raft rage raid rail rain rainbow raise rake rally ram ranch
random rang range ranger rank ransom rap rapid rare rascal rash rat rate rather ratio rattle rave
raven raw ray razor reach react read reader ready real reality realize realm reap rear reason rebel
rebirth recall receipt receive recent recess recipe reckless reckon recline record recover recruit
red reduce reef reel refer refine reflect reform refrain refresh refuge refuse regain regal regard
regime region regret regular reign reject rejoice relate relax relay release relic relief rely remain
remark remedy remember remind remnant remote remove renew renown rent repair repay repeat repent
reply report repose request require rescue research resemble resent reserve reside resign resist
resolve resort resource respect respond rest restore restrain result resume retail retain retire
retreat return reunion reveal revel revenge revenue reverse review revive revolt revolution reward
rhyme rhythm rib ribbon rice rich rid riddle ride rider ridge rifle rift rig right rigid rim ring
riot rip ripe ripple rise risk rite rival river road roam roar roast rob robe robin robot rock rocket
rod rode rogue role roll roman romance romantic roof room roost root rope rose rosy rot rotten rouge
rough round rouse route routine rove row royal rub rubber rubbish ruby rude rue ruffle rug ruin rule
ruler rum rumble rumor run rune rung runner rural rush rust rusty rut
sack sacred sacrifice sad saddle safe safety saga sage said sail saint sake salad salary sale salmon
salt salute salvation same sample sand sane sang sank sap sash sat satin satisfy saturday sauce
sausage savage save savior saw say scale scalp scan scandal scar scarce scare scarf scarlet scary
scatter scene scent scheme scholar school science scissors scold scoop scope scorch score scorn
scorpion scout scowl scramble scrap scrape scratch scream screen screw script scroll scrub sculpture
sea seal seam search season seat second secret section secure see seed seek seem seen seize seldom
select self selfish sell send senior sense sent sentence sentinel separate sequel serene series
serious sermon serpent servant serve service session set settle seven several severe sew shabby shack
shade shadow shady shaft shaggy shake shaken shall shallow sham shame shape share shark sharp shatter
shave shawl she sheaf shear shed sheep sheer sheet shelf shell shelter shepherd sheriff shield shift
shine shiny ship shirt shiver shoal shock shoe shone shook shoot shop shore short shot should
shoulder shout shove shovel show shower shown shred shrewd shriek shrill shrine shrink shroud shrub
shrug shudder shuffle shun shut shuttle shy sick sickle side siege sift sigh sight sign signal
silence silent silk sill silly silver similar simmer simple sin since sincere sinew sing singer
single sink sinner sip sir siren sister sit site six size skate skeleton sketch ski skid skill skim
skin skip skirt skull sky slab slack slain slam slang slant slap slash slate slaughter slave slay
sled sleek sleep sleet sleeve sleigh slender slept slew slice slid slide slight slim slime sling slip
slit slope slot sloth slow slug slum slumber slump slung slush sly smack small smart smash smear
smell smile smirk smith smoke smooth smother smudge smug snack snag snail snake snap snare snarl
snatch sneak sneer sneeze sniff snipe snore snort snout snow snub snug so soak soap soar sob sober
soccer social society sock soda sofa soft soil sojourn solace solar sold soldier sole solemn solid
solitary solitude solo solve some somebody someone something sometimes somewhere son sonata song sonic
soon soot soothe sorcery sore sorrow sorry sort sought soul sound soup sour source south sovereign
sow space spade span spare spark sparkle sparrow spat spawn speak spear special species speck
spectacle spectrum speech speed spell spend spent sphere spice spider spike spill spin spine spiral
spire spirit spit spite splash splendid splendor splinter split spoil spoke spoken sponge spool spoon
sport spot spouse spout sprain sprang sprawl spray spread spree sprig spring sprinkle sprint sprite
sprout spruce sprung spun spur spurn spy squad squall square squash squat squeak squeal squeeze squid
squint squire squirm squirrel stab stable stack stadium staff stag stage stagger stain stair stake
stale stalk stall stamp stance stand standard stanza staple star starch stare stark start startle
starve state station statue status stay stead steady steak steal steam steed steel steep steer stem
step stern stew steward stick stiff stifle still sting stink stir stitch stock stole stomach stone
stony stood stool stoop stop store stork storm story stout stove straight strain strait strand
strange strap strategy straw stray streak stream street strength stress stretch strew strict stride
strife strike string strip stripe strive stroke stroll strong struck struggle strum strung strut stub
stubborn stuck stud student studio study stuff stumble stump stung stun stunt stupid sturdy style
subdue subject sublime submit substance subtle suburb subway succeed success such suck sudden sue
suffer sugar suggest suit suite suitor sulk sullen sulphur sultan sultry sum summer summit summon sun
sunday sung sunk sunny sunrise sunset sunshine super superb supper supple supply support suppose
supreme sure surf surface surge surgeon surly surmise surpass surplus surprise surrender surround
survey survive suspect suspend suspense sustain swagger swallow swam swamp swan swap swarm swarthy
sway swear sweat sweater sweep sweet swell swept swerve swift swill swim swindle swine swing swipe
swirl swish switch swivel swoon swoop sword swore sworn swum swung syllable symbol sympathy symphony
symptom syrup system
table tablet tack tackle tact tactics tag tail tailor taint take taken tale talent talk tall tally
talon tame tan tangle tank tap tape taper tar tardy target tariff tarnish tarry tart task taste tasty
tattoo taught taunt taut tavern tax taxi tea teach teacher team tear tease tech tedious teem teeth
telephone tell temper temple tempo tempt ten tenant tend tender tennis tenor tense tent tenth term
terrace terrible terrific terror test text texture than thank that thatch thaw the theater theft
their theirs them theme themselves then theory there these they thick thicket thief thigh thimble
thin thing think third thirst thirty this thistle thither thong thorn thorough those thou though
thought thousand thrall thrash thread threat three threshold threw thrice thrift thrill thrive throat
throb throne throng throttle through throw thrown thrush thrust thud thug thumb thump thunder
thursday thus thwart tick ticket tickle tide tidings tidy tie tier tiger tight tile till tilt timber
time timid tin tinder tinge tingle tinker tinkle tint tiny tip tiptoe tire tired tissue titan title
to toad toast tobacco today toe together toil token told toll tomato tomb tomorrow ton tone tongs
tongue tonight too took tool tooth top topic topple torch tore torment torn tornado torrent tortoise
torture toss total totter touch tough tour tournament tow toward towel tower town toy trace track
tract trade tradition traffic tragedy trail train trait traitor tramp trample trance tranquil
transfer transform transit translate trap trapeze trash travel tray tread treason treasure treat
treaty treble tree trek trellis tremble tremendous tremor trench trend trespass tress trial triangle
tribe tribute trick trickle trifle trigger trill trim trinity trinket trio trip triple triumph trod
troll troop trophy trot trouble trough trousers trout trowel truant truce truck trudge true truly
trumpet trunk truss trust truth try tryst tub tube tuck tuesday tuft tug tuition tulip tumble tumult
tuna tune tunnel turban turf turkey turmoil turn turnip turtle tusk tutor twain twang tweed twelve
twenty twice twig twilight twin twine twinkle twirl twist twitch twitter two type tyrant
udder ugly ulcer ultimate umbrella umpire unable unaware unbound uncle under undergo understand
undertake undone undying unfair unfold unhappy unicorn uniform union unique unit unite unity universe
unknown unless unlike unlock unreal until unto unusual unveil up upon upper upright uproar upset
upside upstairs upward urban urchin urge urgent urn us use used useful usual usurp utmost utter
vacant vacation vacuum vagabond vague vain vale valet valiant valid valley valor value valve van
vandal vane vanguard vanish vanity vanquish vapor variety various varnish vary vase vassal vast vat
vault vaunt veer vegetable vehicle veil vein velocity velvet vend vendor vengeance venison venom vent
venture venue verb verdant verdict verge verify verily verse version vertical very vessel vest veteran
vex via viaduct vial vibrant vibrate vibe vicar vice vicinity vicious victim victor victory victual
video vie view vigil vigor vile villa village villain vine vinegar vintage viola violate violence
violent violet violin viper virgin virile virtual virtue virus visa visage viscount visible vision
visit visitor visor vista visual vital vivid vixen vocabulary vocal vocation vogue voice void
volcano volley volume voluntary volunteer vomit vortex vote vouch vow vowel voyage vulgar vulture
wade wafer waft wag wage wager wagon waif wail waist wait waiter waive wake walk wall wallet wallow
walnut walrus waltz wan wand wander wane want wanton war warble ward warden wardrobe ware warm warmth
warn warp warrant warren warrior wart wary was wash wasp waste watch water wave waver wax way we weak
wealth wean weapon wear weary weasel weather weave web wed wedding wedge wednesday weed week weep
weigh weight weir weird welcome weld welfare well welt wench wend went wept were west wet whack whale
wharf what whatever wheat wheedle wheel wheeze whelp when whence whenever where whereas whereby
wherein whereof whereupon wherever whet whether whey which whiff while whilst whim whimper whimsy
whine whinny whip whir whirl whisk whisker whiskey whisper whist whistle whit white whither whittle
whiz who whoever whole wholesome wholly whom whoop whose why wick wicked wicket wide widen widow
width wield wife wig wigwam wild wilderness wile will willing willow wilt wily win wince winch wind
windmill window windy wine wing wink winner winnow winter wintry wipe wire wiry wisdom wise wish wisp
wistful wit witch with withal withdraw wither withhold within without withstand witness witty wizard
woe woeful woke wold wolf woman womb women won wonder wondrous wont woo wood wooden woof wool word
wore work worker workshop world worm worn worry worse worship worst worsted worth worthy would wound
wove woven wraith wrangle wrap wrath wreak wreath wreathe wreck wren wrench wrest wrestle wretch
wriggle wring wrinkle wrist writ write writer writhe written wrong wrote wrought wrung wry
yacht yam yank yard yarn yawn ye yea year yearn yeast yell yellow yelp yeoman yes yesterday yet yew
yield yoke yolk yon yonder yore you young your yours yourself youth yule
zany zeal zealot zealous zebra zenith zephyr zero zest zigzag zinc zip zipper zither zodiac zombie
zone zoo zoom
boy girl gonna wanna gotta yeah nah mr mrs ms dr jr sr vs etc ok one-shot forever everyday whatever
i im me my mine our us he him she it they them
"""

_SPANISH = """
a abajo abierto abismo abrazo abrir abuelo acá acabar acaso acción acero actor acuerdo adelante
además adentro adiós adónde afuera agua aguja ahí ahogar ahora aire ajeno al ala alba alcanzar alegre
alegría algo alguien algún alguno aliento alma alrededor alto altura alzar allá allí amable amanecer
amante amar amargo amarillo ambos amigo amistad amo amor ancho andar ángel anillo animal ánimo anoche
ante antes antiguo anunciar año apagar aparecer apenas aplauso apoyo aprender aquel aquí árbol arco
arder arena arma armadura armonía arriba arte asesino así asiento asombro atacar ataque atar atardecer
atrás atravesar aún aunque aurora ausencia ave aventura avión ayer ayuda ayudar azar azúcar azul
bailar baile bajar bajo bala balance balcón banco banda bandera baño barco barrio barro base bastante
batalla bebé beber beso bestia bien bienvenido blanco boca boda bola bolsa bomba bondad bonito borde
bosque botella brazo breve brillante brillar brillo brisa broma bruja bruma brusco bueno burbuja
burla busca buscar
caballero caballo cabello caber cabeza cabo cada cadena caer café caída caja calavera calle calma
calor callar cama cambiar cambio caminar camino campana campo canción cansado cantante cantar cantidad
canto capa capaz capitán capítulo cara carácter carga cariño carne caro carrera carta casa casi caso
castillo casualidad causa cazar cazador cegar cena ceniza centro cerca cerebro cerrar cerro cielo cien
ciencia cierto cima cinco cine cinta círculo cita ciudad claro clase clave clima cobarde cobre coche
cocina código coger cola color columna combate comenzar comer cometa comida como cómo compañero
compañía comparar compartir completo comprar comprender con concierto condena confiar confianza
conmigo conocer conquista conseguir consejo consigo construir contar contener contento contestar
contigo continuar contra corazón coro corona correr corriente cortar corte corto cosa cosecha costa
costumbre crear crecer creer crepúsculo criatura crimen cristal cruel cruz cruzar cuadro cual cuál
cualquier cuando cuándo cuanto cuánto cuarto cuatro cubrir cuchillo cuello cuenta cuento cuerda cuerpo
cueva cuidado cuidar culpa cultura cumbre cumplir cuna cura curioso curso curva cuyo
dado dama danza daño dar dato de deber débil decidir decir dedo defender dejar del delante delgado
delicado delirio demás demasiado demonio dentro deporte derecho derrota desafío desastre descansar
descanso desconocido descubrir desde desear deseo desierto desnudo despacio despedida despertar
después destino destruir detalle detener detrás deuda día diablo diamante diario dibujo dicha dicho
diente diferente difícil dinero dios diosa dirección directo dirigir disco disfraz disparo distancia
distinto diverso divino doble doce dolor domingo don donde dónde doña dorado dormir dos dragón drama
duda dueño dulce durante durar duro
e ebrio eco edad edificio efecto ejemplo ejército el él elegir elemento elevar ella ellas ellos
embargo emoción emperador empezar empleo empujar en enamorado encantar encanto encender encima
encontrar encuentro enemigo energía enero enfermo enfrentar engaño enigma enojo enorme enseñar
entender entero entonces entrada entrar entre entregar enviar época equipo error esa escalera escapar
escena esclavo escoger esconder escribir escuchar escudo escuela ese esfera esfuerzo eso espacio
espada espalda espanto especial especie espejo espera esperanza esperar espina espíritu esposa espuma
esquina esta estación estado estallar estampa estar este esto estrecho estrella estribillo estruendo
estudiar estudio eterno evitar exacto examen excelente excepto exigir existir éxito experiencia
explicar explosión expresar extenso extraño extremo
fábrica fábula fácil falda falso falta faltar fama familia famoso fantasía fantasma faro fase
fatal favor fe febrero fecha felicidad feliz femenino fenómeno feo feroz ferrocarril fértil festival
fiel fiera fiesta figura fijar fijo fila filo fin final fingir fino firma firme física flaco flama
flauta flecha flor florecer flotar fluir fondo forma formar fortaleza fortuna forzar foto fracaso
frágil fragmento francés frase fraternidad frecuente freno frente fresco frío frontera fruta fruto
fuego fuente fuera fuerte fuerza fuga fugaz fumar función fundar furia furor futuro
gala galaxia galería gallo gana ganar gato gaviota gemelo gemido generación general género genio gente
gesto gigante girar giro gitano glacial globo gloria gobierno golpe golpear gordo gota gozar gozo
gracia gracioso grado gran grande grandeza grano gratis grave gris gritar grito grueso grupo guante
guapo guardar guardia guerra guerrero guía guiar guitarra gusano gustar gusto
haber habitación habitar hábito hablar hacer hacha hacia hada hallar hambre harto hasta hay hazaña
hecho hechizo helado helar hembra herencia herida herir hermana hermano hermoso héroe heroína hervir
hielo hierba hierro hija hijo hilo himno hincar historia hogar hoguera hoja hola hombre hombro hondo
honor honra hora horizonte horno horror hospital hotel hoy hueco huella huérfano huerto hueso huésped
huevo huida huir humano humedad húmedo humilde humo humor hundir huracán
ida idea ideal idéntico idioma idiota ídolo iglesia ignorar igual ilusión imagen imaginar imán
impacto imperio imponer importar imposible impulso incapaz incendio incierto inclinar incluso increíble
indicar índice indio inferior infierno infinito influencia informar ingenio ingenuo inglés inicio
inmenso inmortal inocente inquieto insecto insistir instante instinto instrumento insulto intenso
intentar intento interés interior internacional interno íntimo inútil invadir invasión invencible
inventar invierno invisible invitar ir ira iris isla itinerario izquierdo
jamás jardín jaula jefe jinete jornada joven joya júbilo juego jueves juez jugador jugar juguete juicio
julio jungla junio junto jurar justicia justo juventud juzgar
la laberinto labio labor lado ladrar ladrón lago lágrima laguna lamento lámpara lana lance lanzar
largo las lástima lastimar lata latido látigo latir lavar lazo le leal lección leche lecho lector leer
legión lejano lejos lema lengua lenguaje lento león les letra levantar leve ley leyenda libertad
librar libre libro licor líder liebre lienzo ligero límite limón limosna limpiar limpio linaje lince
lindo línea lino linterna lío líquido lirio liso lista listo litro liviano llama llamar llano llanto
llanura llave llegada llegar llenar lleno llevar llorar llover lluvia lo lobo local loco locura lodo
lógico lograr logro loma lomo lona lord loro losa lote lotería loza luces lucero lucha luchar lucir
luego lugar lujo lumbre luminoso luna lunar lunes lustre luto luz
macho madera madre madrugada maduro maestro magia mágico magnífico mago maíz majestad mal maldad
maldecir maldición maldito maleta maleza malo mamá manada manantial mancha mandar mandato mando manera
manga mango manía manifiesto mano manso manta mantener manzana mañana mapa máquina mar maravilla marca
marcar marcha marchar marco marea mareo marfil margen marido marina marinero mariposa mármol marrón
martes martillo marzo mas más masa máscara masculino masticar mástil matar mate materia material
materno matiz matrimonio máximo mayo mayor mayoría me mecánico mecha medalla media mediano medianoche
médico medida medio mediodía medir meditar médula mejilla mejor mejorar melancolía melena melodía
melón memoria mención mendigo menear menor menos mensaje mente mentir mentira menudo mercado merced
merecer merienda mérito mero mes mesa meta metal meter método metro mezcla mezclar mi mí mía miedo
miel miembro mientras miércoles miga mil milagro milicia militar milla millar millón mimar mimo mina
mineral miniatura mínimo ministro minoría minuto mío mira mirada mirador mirar misa miserable miseria
misión mismo misterio misterioso mitad mito mixto mochila moda modelo moderno modesto modo mofa moho
mojar molde moler molestar molino momento monarca moneda monja monje mono monstruo montaña montar
monte montón monumento morada morado moral morder moreno morir moro mortal mosca mostrar mote motín
motivo motor mover móvil movimiento mozo muchacha muchacho muchedumbre mucho mudanza mudar mudo mueble
mueca muela muelle muerte muerto muestra mugre mujer mula muleta multa multitud mundial mundo muñeca
muñeco muralla murciélago murmullo muro musa músculo museo musgo música músico muslo mutuo muy
nacer nacimiento nación nada nadar nadie naipe nana naranja nariz narrar nata natal natural naturaleza
naufragio náufrago naval nave navegar navidad navío neblina necesario necesidad necesitar necio néctar
negar negativo negocio negro nene nervio nervioso neto neutro nevada nevar ni nido niebla nieta nieto
nieve niña niñez niño nítido nivel no noble noción nocivo nocturno noche nodriza nogal nómada nombrar
nombre norma normal norte nos nosotros nostalgia nota notable notar noticia novedad novela noveno
noventa novia noviembre novillo novio nube nublado nuca núcleo nudo nuestro nueva nueve nuevo nuez
nulo numen número numeroso nunca nupcial nutrir
o oasis obedecer obediente objeto oblicuo obligar obra obrar obrero obsequio observar obstáculo
obstinado obtener obvio ocasión ocaso occidente océano ocho ocio octubre ocultar oculto ocupar ocurrir
odiar odio odisea oeste ofender ofensa oferta oficial oficio ofrecer ofrenda ogro oído oír ojalá
ojeada ojo ola oleada oler olfato olimpo oliva olivo olla olmo olor oloroso olvidar olvido ombligo
omitir once onda ondear ondulado onza opaco ópalo opción ópera operar opinar opinión oponer
oportunidad oportuno opresión oprimir opuesto opulencia oración oráculo orador oral orar orbe órbita
orden ordenar ordinario oreja orfandad orgánico organismo organizar órgano orgía orgullo orgulloso
oriente orificio origen original originar orilla orín orla ornamento oro orquesta orquídea ortiga oruga
os osadía osado osar oscilar oscurecer oscuridad oscuro oso ostentar ostra otoño otorgar otro ovación
óvalo oveja ovillo óxido oxígeno oyente
pabellón pacer paciencia paciente pacífico pactar pacto padecer padre padrino paga pagano pagar página
pago país paisaje paisano paja pajar pájaro paje pala palabra palacio paladar paladín palanca palco
paleta pálido palillo paliza palma palmada palmera palo paloma palpar palpitar pálpito pampa pan pana
panal pandilla panel pánico panorama pantalla pantalón pantano pantera paño pañuelo papa papá papel
paquete par para parábola parada paradero parado parador paraguas paraíso paraje paralelo paralizar
páramo parar parásito parcela parche parcial pardo parecer parecido pared pareja parejo parentesco
paréntesis paria parida pariente parir parlamento parlante parlar paro parodia párpado parque parra
párrafo parranda parrilla párroco parroquia parsimonia parte partero partición participar partícula
particular partida partidario partido partir parto parvo pasa pasada pasadizo pasado pasador pasaje
pasajero pasamano pasaporte pasar pasarela pasatiempo pascua pase pasear paseo pasillo pasión pasivo
pasmar pasmo paso pasta pastar pastel pastilla pasto pastor pata patada patán patata patear patente
paterno patético patíbulo patilla patín patinar patio pato patraña patria patriarca patrimonio patriota
patrocinar patrón patrulla paulatino pausa pausado pauta pava pavimento pavo pavor payaso paz peaje
peatón peca pecado pecador pecar pecera pecho pechuga peculiar pedagogo pedal pedante pedazo pedernal
pedestal pedestre pediatra pedido pedigrí pedir pedrada pedrea pedrería pega pegajoso pegamento pegar
peinado peinar peine pelaje pelar peldaño pelea pelear pelele peletero peliagudo pelícano película
peligrar peligro peligroso pelirrojo pellejo pellizcar pellizco pelo pelota pelotón peluca peludo
peluquería pelusa pelvis pena penacho penal penalidad penar pendencia pender pendiente péndulo
penetrante penetrar península penitencia penoso pensador pensamiento pensar pensativo pensión penúltimo
penumbra penuria peña peñasco peón peonza peor pepino pepita pequeñez pequeño pera percance percatar
percha percibir percusión perder pérdida perdido perdigón perdiz perdón perdonar perdurar perecer
peregrino pereza perezoso perfección perfecto perfidia pérfido perfil perforar perfumar perfume
pergamino pericia periferia perilla perímetro periódico periodista periodo peripecia periquito
periscopio perito perjudicar perjuicio perjurar perla permanecer permanente permiso permitir permutar
pernicioso pernil pernoctar pero perorata perpendicular perpetrar perpetuar perpetuo perplejo perra
perrera perro perseguir perseverar persiana persistir persona personaje personal personalidad
perspectiva perspicaz persuadir persuasión pertenecer pertenencia pértiga pertinaz pertinente
pertrechos perturbar perversidad perverso pervertir pesa pesadez pesadilla pesado pesadumbre pésame
pesar pesaroso pesca pescadería pescado pescador pescar pescuezo pesebre peseta pesimismo pésimo peso
pesquero pesquisa pestaña pestañear peste pestillo petaca pétalo petardo petición petirrojo petrificar
petróleo petulante peyorativo pez pezón pezuña piadoso pianista piano piar piara pica picacho picada
picadero picadillo picado picador picadura picante picaporte picar picardía pícaro picazón pichón pico
picor picotazo picotear pictórico pie piedad piedra piel pienso pierna pieza pifia pigmento pijama pila
pilar píldora pillaje pillar pillo pilón pilotar piloto piltrafa pimienta pimiento pimpollo pinacoteca
pináculo pinar pincel pinchar pinchazo pinche pincho pingajo pingüe pingüino pino pinta pintado pintar
pintor pintoresco pintura pinza piña piñata piñón pío piojo pionero pipa pipeta pipiolo pique piqueta
piquete pira piragua pirámide pirata piratear pirenaico pirómano piropo pirotecnia pirueta pisada
pisapapeles pisar piscina piscis piso pisotear pisotón pista pistacho pistola pistón pitada pitar
pitido pitillera pitillo pito pitón pitonisa pitorreo pizarra pizarrón pizca
que qué quebrada quebradizo quebrado quebrantar quebranto quebrar quedar quedo quehacer queja quejarse
quejido quejoso quema quemado quemadura quemar querella querer querido querubín queso quicio quiebra
quiebro quien quién quienquiera quieto quietud quijada quijote quilate quilla quimera química químico
quimono quina quincalla quince quincena quiniela quinientos quinina quinqué quinquenio quinta quinteto
quintilla quinto quintuplicar quiosco quirófano quiromancia quirúrgico quisquilla quisquilloso quiste
quitamanchas quitanieves quitar quitasol quite quizá quizás
sábado sol solo sombra sombrero son sonar sonido sonreír sonrisa soñar soplo sorpresa suave subir
suceder suelo sueño suerte sufrir sur suspiro su sus suyo
tal talento también tambor tampoco tan tanto tarde tarea te teatro techo tecla tela telón tema temblar
temer temor templo temporada temprano tenaz tender tener tentación teoría tercero terco terminar
término ternura terremoto terreno terrible territorio terror tesoro testigo texto ti tibio tiempo
tienda tierno tierra tigre timbre tímido tinieblas tinta tío típico tipo tira tirano tirar tiro títere
título tiza toalla tobillo tocar todavía todo toldo tolerar toma tomar tonada tono tontería tonto tope
toque torbellino torcer torero tormenta tormento tornar torneo torno toro torpe torre torrente tortuga
tortura tos tosco toser total trabajar trabajo tradición traducir traer tráfico tragar tragedia trago
traición traidor traje trama tramo trampa trance tranquilo transformar tranvía trapo tras trasero
trasladar traspasar trastorno tratar trato través travesía travieso trayecto traza trazar trébol trece
trecho tregua treinta tremendo tren trenza trepar tres treta triángulo tribu tribuna tributo trigo
trillar trimestre trinar trinchera trineo trino trío tripa triple tripulación triste tristeza triunfar
triunfo trivial trofeo trompa trompeta trono tropa tropezar tropiezo trotar trote trovador trozo truco
trueno trueque tu tú tubo tuerca tulipán tumba tumbar tumor tumulto túnel túnica tupido turbar turbio
turno tutor tuyo
u último umbral un una único unidad uniforme unión unir universal universo uno unos untar uña urbano
urdir urgente urna usar uso usted usual útil utilizar utopía uva
vaca vacaciones vaciar vacilar vacío vagabundo vagar vago vaina vaivén vajilla vale valentía valer
valeroso válido valiente valioso valla valle valor vals válvula vampiro vanidad vano vapor vaquero
vara varar variable variar variedad varilla vario varón vasallo vasija vaso vástago vasto vaticinio
vecindad vecino veda vedar vega vegetal vehemencia vehículo veinte vejez vela velada velar velero
veleta vello velo velocidad veloz vena venado vencedor vencer vencido venda vendar vendaval vender
vendimia veneno venenoso venerable venerar venganza vengar venia venidero venir venta ventaja ventana
ventilar ventisca ventura venturoso ver vera veracidad verano veras veraz verbal verbena verbo verdad
verdadero verde verdugo verdura vereda veredicto vergel vergonzoso vergüenza verídico verificar verja
verosímil versado versar versátil versículo versión verso vértebra verter vertical vértice vertiente
vertiginoso vértigo vesícula vespertino vestíbulo vestido vestidura vestigio vestir vestuario veta
vetar veterano veterinario veto vetusto vez vía viable viaducto viajar viaje viajero vianda víbora
vibración vibrar vicario viceversa viciar vicio vicioso vicisitud víctima victoria victorioso vid vida
vidente vídeo vidriera vidrio vieja viejo viento vientre viernes viga vigente vigía vigilancia vigilar
vigilia vigor vigoroso vil vileza villa villancico villanía villano vilo vinagre vincular vínculo
vindicar vino viña viñeta violáceo violación violar violencia violento violeta violín violón viraje
virar virgen viril virtual virtud virtuoso viruela virulento viruta visado visaje víscera viscoso
visera visible visigodo visillo visión visionario visita visitar vislumbrar viso víspera vista vistazo
visto vistoso visual vital vitalicio vitalidad vitamina viticultor vítor vitorear vítreo vitrina
vituallas vituperar vituperio viudedad viudez viudo vivacidad vivaracho vivaz víveres vivero viveza
vívido vividor vivienda viviente vivificar vivir vivo vizconde vocablo vocabulario vocación vocal
vocear vocerío vociferar volador volandas volante volar volátil volcán volcar voleo voltaje voltear
voltereta voluble volumen voluminoso voluntad voluntario voluptuoso volver vomitar vómito voracidad
vorágine voraz vórtice vos vosotros votación votante votar votivo voto voz vozarrón vuelco vuelo
vuelta vuelto vuestro vulgar vulgaridad vulgo vulnerable vulnerar
y ya yacer yacimiento yate yedra yegua yelmo yema yerba yermo yerno yerro yerto yesca yeso yo yodo
yugo yunque yunta
zafiro zaguán zaherir zahorí zalamería zalamero zamarra zambo zambomba zambullir zampar zanahoria zanca
zancada zanco zancudo zángano zanja zanjar zapapico zapatazo zapateado zapatear zapatería zapatero
zapatilla zapato zar zarabanda zaranda zarandear zarcillo zarco zarpa zarpar zarpazo zarza zarzal
zarzamora zarzuela zascandil zigzag zócalo zoco zodiaco zona zoología zoológico zopenco zoquete zorra
zorro zozobra zozobrar zueco zulo zumbar zumbido zumo zurcir zurdo zurra zurrar zurrón zutano
"""

_WORDS = frozenset((_ENGLISH + _SPANISH).split())
# Terminación -> con qué se puede sustituir para llegar a la palabra de la lista.
_ENDINGS = (
    ("ies", ("y",)), ("es", ("",)), ("s", ("",)), ("ing", ("", "e")), ("ed", ("", "e")),
    ("er", ("", "e")), ("est", ("", "e")), ("ly", ("",)), ("a", ("o",)), ("'s", ("",)),
)


def is_common(word: str) -> bool:
    """``word`` en minúsculas."""
    if word in _WORDS:
        return True
    return any(
        word.endswith(ending) and len(word) > len(ending) + 1 and word[: -len(ending)] + new in _WORDS
        for ending, replacements in _ENDINGS
        for new in replacements
    )
