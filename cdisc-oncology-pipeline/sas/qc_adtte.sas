/*=============================================================================
  Programme : qc_adtte.sas
  Étude     : SIM-ONC-301 (données simulées)
  Objet     : double programmation en SAS de ADTTE (PFS, OS) à partir des
              SDTM au format XPT, comparaison avec la production R/{admiral}
              (PROC COMPARE), puis analyses de survie (LIFETEST, PHREG).
  Exécution : SAS 9.4 ou SAS OnDemand for Academics (gratuit).
              Adapter la macro-variable ROOT au dossier du projet.
=============================================================================*/

%let root = /home/&sysuserid./cdisc-oncology-pipeline;   /* <-- à adapter */

/*--- 1. Lecture des fichiers de transport (XPT v5) --------------------------*/
%macro readxpt(dir=, ds=);
  libname x&ds. xport "&root./data/&dir./&ds..xpt";
  data work.&ds.; set x&ds..&ds.; run;
  libname x&ds. clear;
%mend readxpt;

%readxpt(dir=sdtm, ds=dm);
%readxpt(dir=sdtm, ds=ds);
%readxpt(dir=sdtm, ds=rs);
%readxpt(dir=sdtm, ds=ex);
%readxpt(dir=adam, ds=adtte);

/*--- 2. Variables de base par patient ---------------------------------------*/
proc sql;
  create table base as
  select d.usubjid,
         d.arm                                   as trt01p length=40,
         input(d.dthdtc,   ?? yymmdd10.)         as dthdt   format=date9.,
         input(d.rfpendtc, ?? yymmdd10.)         as rfpendt format=date9.,
         input(r.dsstdtc,  ?? yymmdd10.)         as randdt  format=date9.,
         x.lastex                                format=date9.
  from dm as d
       left join (select usubjid, dsstdtc from ds where dsdecod = 'RANDOMIZED') as r
         on d.usubjid = r.usubjid
       left join (select usubjid, max(input(exendtc, yymmdd10.)) as lastex
                  from ex group by usubjid) as x
         on d.usubjid = x.usubjid
  order by d.usubjid;

  /* Première progression et dernière évaluation adéquate (RECIST 1.1) */
  create table tumor as
  select usubjid,
         min(case when rsstresc = 'PD' then input(rsdtc, yymmdd10.) end)
           as pddt format=date9.,
         max(case when rsstresc in ('CR','PR','SD') then input(rsdtc, yymmdd10.) end)
           as ladt format=date9.
  from rs
  where rstestcd = 'OVRLRESP'
  group by usubjid
  order by usubjid;
quit;

/*--- 3. Dérivation ADTTE (règles du SAP) -------------------------------------*/
data qc_adtte;
  merge base(in=inb) tumor;
  by usubjid;
  if inb;
  length paramcd $8;
  format adt date9.;

  /* PFS : progression ou décès, le premier des deux */
  paramcd = 'PFS';
  if n(pddt, dthdt) > 0 then do; adt = min(pddt, dthdt); cnsr = 0; end;
  else if not missing(ladt) then do; adt = ladt; cnsr = 1; end;
  else do; adt = randdt; cnsr = 1; end;
  aval = round((adt - randdt + 1) / 30.4375, 0.0001);
  output;

  /* OS : décès toutes causes ; sinon censure à la date de dernières nouvelles */
  paramcd = 'OS';
  if not missing(dthdt) then do; adt = dthdt; cnsr = 0; end;
  else do; adt = max(rfpendt, lastex); cnsr = 1; end;
  aval = round((adt - randdt + 1) / 30.4375, 0.0001);
  output;

  keep usubjid paramcd trt01p adt aval cnsr;
run;

proc sort data=qc_adtte; by usubjid paramcd; run;
proc sort data=adtte out=prod(keep=usubjid paramcd trt01p adt aval cnsr);
  by usubjid paramcd;
run;

/*--- 4. Comparaison production / QC -----------------------------------------*/
title "SIM-ONC-301 - Double programmation ADTTE : PROD (R/admiral) vs QC (SAS)";
proc compare base=prod compare=qc_adtte listall
             method=absolute criterion=1.5e-4;  /* AVAL arrondi à 4 décimales (R et SAS
                                                peuvent différer d'une unité au 4e chiffre) */
  id usubjid paramcd;
  var trt01p adt aval cnsr;
run;

/*--- 5. Analyses de survie (doivent reproduire le Tableau 14.2.1) -----------*/
proc sort data=qc_adtte; by paramcd; run;

title "Kaplan-Meier : médianes et IC 95 % (conftype=loglog, défaut SAS)";
ods graphics on;
proc lifetest data=qc_adtte plots=survival(cl atrisk=0 to 30 by 6);
  by paramcd;
  time aval*cnsr(1);
  strata trt01p / test=logrank;
run;

title "Modèle de Cox - méthode d'Efron pour les ex aequo (identique à survival::coxph)";
proc phreg data=qc_adtte;
  by paramcd;
  class trt01p(ref='Placebo') / param=ref;
  model aval*cnsr(1) = trt01p / ties=efron risklimits;
run;
title;
