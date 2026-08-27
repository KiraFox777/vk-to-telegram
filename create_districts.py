import json

districts = {
    "_8mart_": "8 Марта",
    "_ahun_": "Ахуны",
    "_arbek_far_": "Арбеково дальнее",
    "_arbek_near_": "Арбеково ближнее",
    "_arbek_posel_": "Арбеково посёлок",
    "_arbek_zapr_": "Арбеково западное",
    "_argek_zast_": "Арбековская застава",
    "_autodrom_": "Автодром",
    "_autovokz_": "Автовокзал",
    "_besson_": "Бессоновка",
    "_brigad_m_": "Бригада М",
    "_bugrovka_": "Бугровка",
    "_buratino_": "Буратино",
    "_center_": "Центр",
    "_globus_": "Глобус",
    "_gpz24_": "ГПЗ-24",
    "_horizont_": "Горизонт",
    "_kpd_": "КПД",
    "_krivozer_": "Кривозерье",
    "_majak_": "Маяк",
    "_manchzur_": "Маньчжурия",
    "_michurin_": "Мичурин",
    "_montaj_": "Монтажный",
    "_myasokomb_": "Мясокомбинат",
    "_okrujhnaya_": "Окружная",
    "_pamyatnik_pobedi_": "Памятник Победы",
    "_penza_2_": "Пенза-2",
    "_penza_3_": "Пенза-3",
    "_politeh_": "Политех",
    "_sever_": "Север",
    "_shuist_": "Шуист",
    "_sovhoz_tehn_": "Совхоз-техникум",
    "_strela_": "Стрела",
    "_suvorovsk_centr_": "Суворовский центр",
    "_tambov_zast_": "Тамбовская застава",
    "_teplichn_": "Тепличный",
    "_tern_hidrostroy_": "Терновский гидрострой",
    "_tern_mezjdurech_": "Терновка Междуречье",
    "_tern_sputnik_": "Терновка Спутник",
    "_ternovk_": "Терновка",
    "_uhtinka_": "Ухтинка",
    "_uzhn_pol_": "Южная поляна",
    "_veselov_": "Весёловка",
    "_voen_city_": "Военный городок",
    "_zacechn_": "Засечное",
    "_zapad_pol_": "Западная поляна",
    "_zarechn_": "Заречный",
    "_zarya_": "Заря",
    "_zarya_one_": "Заря-1",
    "_zavod_": "Заводской"
}

out = r"D:\ВАЖНОЕ\База Базы данных\All\districts.json"

with open(out, "w", encoding="utf-8") as f:
    json.dump(districts, f, ensure_ascii=False, indent=2)

print("Готово:", out)
print("Районов:", len(districts))
