/*=============================================================================
  Programme : modeles_mixtes.sas
  Objet     : mêmes analyses que R/01_analyse.R, en SAS
              - PROC MIXED   : score d'autonomie, effets aléatoires EHPAD et
                               résident (intercept + pente), ddl de Satterthwaite
              - PROC GLIMMIX : dénutrition (binaire), GLMM logistique
  Données   : data/ehpad_longitudinal.csv (simulées)
  Exécution : SAS 9.4 ou SAS OnDemand for Academics (gratuit).
              Adapter la macro-variable ROOT au dossier du projet.
=============================================================================*/

%let root = /home/&sysuserid./mixed-models-ehpad;   /* <-- à adapter */

proc import datafile="&root./data/ehpad_longitudinal.csv"
            out=ehpad dbms=csv replace;
  guessingrows=max;
run;

data ehpad;
  set ehpad;
  age_c = age - 85;              /* âge centré, comme en R */
run;

/*--- 1. Modèle naïf (ignore la hiérarchie) : erreurs-types trop optimistes --*/
title "Modèle naïf (MCO)";
proc glm data=ehpad;
  class bras(ref='Controle') demence(ref='0');
  model score = bras mois bras*mois age_c demence / solution;
run; quit;

/*--- 2. Intercepts aléatoires EHPAD et résident -----------------------------*/
title "Modèle mixte : intercepts aléatoires EHPAD et résident (ML)";
proc mixed data=ehpad method=ml;
  class ehpad id bras(ref='Controle') demence(ref='0');
  model score = bras mois bras*mois age_c demence / solution ddfm=satterthwaite;
  random intercept / subject=ehpad;
  random intercept / subject=id(ehpad);
run;

/*--- 3. Modèle final : + pente aléatoire par résident (REML) ----------------*/
/* type=un : covariance libre entre intercept et pente du résident            */
title "Modèle mixte final : intercept + pente aléatoires par résident (REML)";
proc mixed data=ehpad method=reml covtest;
  class ehpad id bras(ref='Controle') demence(ref='0');
  model score = bras mois bras*mois age_c demence / solution cl ddfm=satterthwaite;
  random intercept / subject=ehpad;
  random intercept mois / subject=id(ehpad) type=un;
  /* Différence intervention - contrôle à M12 */
  estimate 'Diff. M12 (Intervention - Controle)'
           bras 1 -1  bras*mois 12 -12 / cl;
run;

/*--- 4. GLMM logistique : dénutrition ---------------------------------------*/
/* method=laplace : équivalent de nAGQ = 1 dans lme4::glmer                    */
title "GLMM logistique : dénutrition";
proc glimmix data=ehpad method=laplace;
  class ehpad id bras(ref='Controle') demence(ref='0');
  model denutrition(event='1') = bras mois bras*mois age_c demence
        / dist=binary link=logit solution oddsratio;
  random intercept / subject=ehpad;
  random intercept / subject=id(ehpad);
run;
title;
