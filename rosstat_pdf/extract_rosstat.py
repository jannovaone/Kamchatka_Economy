import argparse, csv, re
from pathlib import Path
import fitz
Y=[2010,2015,2020,2022,2023,2024]; Z=Y[:-1]; L=[2022,2023,2024]; F=[2011,2016,2021,2023,2024,2025]
# PDF page numbers (one-based); columns checked against printed headers.
S=[('2.1',47,'population_end','тыс. человек',Z),('2.2',49,'population_avg','тыс. человек',Z),('2.19',95,'migration_rate','на 10000 человек',Z),('3.1',118,'labor_force','тыс. человек',L),('3.1',118,'participation','%',L,3,6),('3.3',122,'employment_avg','тыс. человек',Y),('3.10',145,'employment_rate','%',L),('3.11',146,'working_age_employment_rate','%',L),('3.14',152,'unemployed','тыс. человек',L,0,6),('3.14',152,'potential_labor_force','тыс. человек',L,3,6),('3.21',166,'unemployment_rate','%',L,0,6),('3.21',166,'registered_unemployment_rate','%',L,3,6),('3.20',164,'registered_unemployed_end','тыс. человек',Y),('3.25',174,'registered_vacancy_need_end','человек',Y),('3.26',176,'registered_unemployed_load','человек на вакансию',Y),('4.1',184,'real_income_index','% к предыдущему году',Y),('4.2',186,'real_wage_index','% к предыдущему году',Y),('4.4',190,'income_monthly_pc','руб.',Y,0,7),('4.6',194,'nominal_wage_monthly','руб.',Y),('4.7',196,'median_wage_april_excl_small','руб.',[2009,2011,2013,2015,2017,2019,2021,2023,2025]),('9.1',434,'grp','млн руб.',Z),('9.2',436,'grp_pc','руб.',Z),('9.3',438,'grp_volume_index','% к предыдущему году',Z),('10.1',452,'investment','млн руб.',Y),('10.2',454,'investment_pc','руб.',Y,0,7),('10.3',456,'investment_volume_index','% к предыдущему году',Y),('12.1',484,'organizations','ед.',Y),('14.1',602,'agriculture','млн руб.',Y,0,7),('14.41',692,'fish_catch','тонн',[2016,2022,2023,2024]),('15.1',696,'construction','млн руб.',Y),('16.1',733,'retail','млн руб.',Y),('16.2',735,'retail_volume_index','% к предыдущему году',Y),('16.3',737,'retail_pc','руб.',Y,0,7),('16.18',768,'paid_services','млн руб.',Y),('16.19',770,'services_volume_index','% к предыдущему году',Y),('16.20',772,'services_pc','руб.',Y,0,7),('20.9',946,'credit_organizations_start','ед.',F),('20.9',948,'bank_branches_start','ед.',F),('20.14',962,'corporate_rub_debt_start','млн руб.',F),('21.1',998,'cpi','% к декабрю предыдущего года',Y)]
# Fixed-column groups preserve distinctions in multi-level headers.
A=['agriculture_forestry_fishing','mining','manufacturing','electricity_gas','water_waste','construction','trade','transport_storage','hospitality','information_communication','real_estate','education','health_social','other']
B=A[:10]+['finance_insurance','real_estate','professional_scientific','administrative_support','public_administration','education','health_social','culture_sport','other_services','households_employers']

def row(doc,n):
 lines=doc[n-1].get_text(sort=True).splitlines(); matches=[l for l in lines if 'Камчатский край' in l]; assert len(matches)==1,(n,matches)
 line=matches[0]; line=line.split('Камчатский край',1)[1] if n in (145,146) else line; chunks=re.split(r'\s{2,}',line.strip().replace('Камчатский край','').strip()); return line,chunks

def number(s):
 s=s.replace('\u00a0',' ').strip(); s=re.sub(r'\s*\d+\)$','',s); s=s.replace(' ','').replace(',','.');
 if s in ['–','—','-','…','...','']: return None
 return float(s) if '.' in s else int(s)
def write(path,rows):
 with path.open('w',encoding='utf-8-sig',newline='') as f:
  w=csv.DictWriter(f,fieldnames=list(rows[0])); w.writeheader(); w.writerows(rows)
def run(pdf,out):
 out.mkdir(parents=True,exist_ok=True); doc=fitz.open(pdf); assert len(doc)==1037,'Expected 2025 edition with 1037 PDF pages'; data=[]; audit=[]
 def add(table,page,key,unit,years,offset=0,count=None,dimension=''):
  line,cells=row(doc,page); count=count or len(years); assert len(cells)==count,(page,cells,count); audit.append(dict(table=table,pdf_page=page,printed_page=page-1,raw_row=line,columns=len(cells)))
  for i,y in enumerate(years):
   j=offset+i; raw=cells[j]; data.append(dict(region='Камчатский край',indicator=key,dimension=dimension,year=y,value=number(raw),unit=unit,raw_value=raw,table=table,pdf_page=page,printed_page=page-1,column=j+1,source=pdf.name))
 for args in S:
  if args[2]=='labor_force': args=(*args,0,6)
  if args[2] in ('employment_rate','working_age_employment_rate'):
   # Two independent tables side by side; isolate right-hand region by coordinates.
   pass
  add(*args)
 for p,keys in [(951,[2011,2016,2021]),(952,[2023,2024,2025]),(969,[2011,2016,2021]),(970,[2023,2024,2025])]:
  table='20.10' if p<960 else '20.16'; names=['deposits_rub_total_start','deposits_rub_corporate_start','deposits_rub_household_start'] if p<960 else ['household_rub_debt_start','housing_rub_debt_start','mortgage_rub_debt_start']
  for i,y in enumerate(keys):
   for j,k in enumerate(names): add(table,p,k,'млн руб.',[y],i*3+j,9)
 for i,k in enumerate(A): add('3.6',131+i//7,'employment_industry_share','%',[2024],i%7,7,k)
 for i,k in enumerate(B): add('9.4',441+i//10,'gva_industry_share','%',[2023],i%10+(1 if i<10 else 0),11 if i<10 else 10,k)
 for i,k in enumerate(['total','state','municipal','private','public_religious','foreign','joint','other_incl_mixed']): add('12.4',492,'ownership_organizations','ед.',[2024],i,8,k)
 for i,k in enumerate(['total','state','municipal','private','public_religious','mixed_russian','foreign_joint']): add('12.7',500,'ownership_turnover','млрд руб.',[2024],i,7,k)
 for page,metric,unit in [(683,'fish_organizations','ед.'),(685,'fish_employees','человек'),(687,'fish_profit','млн руб.'),(689,'fish_loss_share','%')]:
  for offset,dim in [(0,'fishing'),(6,'aquaculture')]: add('14.39',page,metric,unit,Y,offset,12,dim)
 for page,table,k1,k2,u1,u2 in [(402,'7.8','accommodation_count','accommodation_guests','ед.','тыс. человек'),(404,'7.9','tour_firms','tour_packages','ед.','тыс. ед.'),(406,'7.10','domestic_tourists_sent','foreign_tourists_sent','тыс. человек','тыс. человек')]:
  add(table,page,k1,u1,Y,0,12); add(table,page,k2,u2,Y,6,12)
 for page,dim in zip([543,545,547,549],A[1:5]): add('13.1',page,'industrial_shipments','млн руб.',[2017,2018,2020,2022,2023,2024],0,6,dim)
 for page,ys,metric,unit in [(135,[2010,2020],'ownership_employees','тыс. человек'),(136,[2023,2024],'ownership_employees','тыс. человек'),(139,[2010,2020],'ownership_employees_share','%'),(140,[2023,2024],'ownership_employees_share','%')]:
  for i,y in enumerate(ys):
   for j,dim in enumerate(['total','state','municipal','private','public_religious','mixed_russian','foreign_joint']): add('3.7',page,metric,unit,[y],i*7+j,14,dim)
 for i,k in enumerate(A): add('3.5',127+i//7,'employment_industry_count','тыс. человек',[2024],i%7,7,k)
 for i,k in enumerate(['russian_total','state','municipal','private','mixed_russian','foreign','joint']): add('10.5',460,'investment_ownership_share','%',[2024],i,7,k)
 for i,(k,u,y) in enumerate([('area','тыс. км²',2025),('population_jan1','тыс. человек',2024),('employment_overview','тыс. человек',2024),('income_overview','руб.',2024),('consumer_expenses_monthly_pc','руб.',2024),('wage_overview','руб.',2024),('grp_overview','млрд руб.',2023),('investment_overview','млрд руб.',2024),('fixed_assets','млрд руб.',2024)]): add('1.1',23,k,u,[y],i,9)
 for i,(k,u) in enumerate([('mining_overview','млрд руб.'),('manufacturing_overview','млрд руб.'),('electricity_overview','млрд руб.'),('water_overview','млрд руб.'),('agriculture_overview','млрд руб.'),('crop_overview','млрд руб.'),('livestock_overview','млрд руб.'),('housing_completed','тыс. м²'),('retail_overview','млрд руб.'),('profit_total','млрд руб.')]): add('1.1',24,k,u,[2024],i,10)
 for r in data:
  r['value_status']='observed' if r['value'] is not None else ('phenomenon_absent' if r['raw_value'] in ('–','—','-') else 'unavailable')
 write(out/'indicators_long.csv',data); write(out/'extraction_audit.csv',list({(r['table'],r['pdf_page']):r for r in audit}.values()))
 print(len(data),'values;',len(set(r['indicator'] for r in data)),'indicators')
 return data
if __name__=='__main__':
 p=argparse.ArgumentParser(); p.add_argument('pdf',type=Path); p.add_argument('--out',type=Path,default=Path(__file__).parent/'results'); a=p.parse_args(); run(a.pdf,a.out)
