import * as path from "path";
import { CfnOutput, Duration, RemovalPolicy, Stack, StackProps } from "aws-cdk-lib";
import * as dynamodb from "aws-cdk-lib/aws-dynamodb";
import * as iam from "aws-cdk-lib/aws-iam";
import * as lambda from "aws-cdk-lib/aws-lambda";
import * as logs from "aws-cdk-lib/aws-logs";
import * as s3 from "aws-cdk-lib/aws-s3";
import * as s3n from "aws-cdk-lib/aws-s3-notifications";
import * as sns from "aws-cdk-lib/aws-sns";
import * as cloudfront from "aws-cdk-lib/aws-cloudfront";
import * as origins from "aws-cdk-lib/aws-cloudfront-origins";
import * as s3deploy from "aws-cdk-lib/aws-s3-deployment";
import * as subs from "aws-cdk-lib/aws-sns-subscriptions";
import { Construct } from "constructs";

// Capa oficial de Strands (v2 = strands-agents 1.40.0). Misma versión que pyproject.toml.
const STRANDS_LAYER = "arn:aws:lambda:us-east-1:856699698935:layer:strands-agents-py3_12-aarch64:2";

export class AgentStack extends Stack {
  constructor(scope: Construct, id: string, props?: StackProps) {
    super(scope, id, props);

    // Fotos de las hojas de registro. Demo: se borra todo con el stack.
    const bucket = new s3.Bucket(this, "HojasBucket", {
      blockPublicAccess: s3.BlockPublicAccess.BLOCK_ALL,
      enforceSSL: true,
      encryption: s3.BucketEncryption.S3_MANAGED,
      removalPolicy: RemovalPolicy.DESTROY,
      autoDeleteObjects: true,
    });

    // Un item por renglon de cada hoja. hoja = key del objeto en S3.
    const table = new dynamodb.Table(this, "ResultadosTable", {
      tableName: "brigada-resultados",
      partitionKey: { name: "hoja", type: dynamodb.AttributeType.STRING },
      sortKey: { name: "renglon", type: dynamodb.AttributeType.NUMBER },
      billingMode: dynamodb.BillingMode.PAY_PER_REQUEST,
      removalPolicy: RemovalPolicy.DESTROY,
    });

    // Segundo caso de uso, mismo patrón: un item por renglón de cada lista de facturas. lista = key en S3.
    const facturas = new dynamodb.Table(this, "FacturasTable", {
      tableName: "facturas-resultados",
      partitionKey: { name: "lista", type: dynamodb.AttributeType.STRING },
      sortKey: { name: "renglon", type: dynamodb.AttributeType.NUMBER },
      billingMode: dynamodb.BillingMode.PAY_PER_REQUEST,
      removalPolicy: RemovalPolicy.DESTROY,
    });

    // Correo a la coordinadora cuando el agente encuentra un resultado anormal.
    // El correo se pasa al desplegar: AVISO_EMAIL=tu@correo ./deploy.sh (no se guarda en el repo).
    const topic = new sns.Topic(this, "AvisosTopic", { topicName: "agent-dash-avisos" });
    const email = process.env.AVISO_EMAIL;
    if (email) topic.addSubscription(new subs.EmailSubscription(email));

    const fn = new lambda.Function(this, "AgentFn", {
      functionName: "agent-dash",
      runtime: lambda.Runtime.PYTHON_3_12,
      architecture: lambda.Architecture.ARM_64,
      handler: "handler.handler",
      code: lambda.Code.fromAsset(path.join(__dirname, "../../agent"), {
        exclude: ["__pycache__", "*.pyc"],
      }),
      layers: [lambda.LayerVersion.fromLayerVersionArn(this, "Strands", STRANDS_LAYER)],
      timeout: Duration.seconds(120),
      memorySize: 1024,
      // S3 invoca async: sin reintentos para no duplicar resultados.
      retryAttempts: 0,
      environment: {
        MODEL_ID: process.env.MODEL_ID ?? "us.anthropic.claude-sonnet-4-6",
        TABLE_NAME: table.tableName,
        FACTURAS_TABLE: facturas.tableName,
        TOPIC_ARN: topic.topicArn,
      },
      logGroup: new logs.LogGroup(this, "AgentLogs", { retention: logs.RetentionDays.ONE_WEEK }),
    });

    // Bedrock: solo invocar modelos (perfiles de inferencia cross-region incluidos).
    fn.addToRolePolicy(
      new iam.PolicyStatement({
        actions: ["bedrock:InvokeModel", "bedrock:InvokeModelWithResponseStream"],
        resources: [
          "arn:aws:bedrock:*::foundation-model/*",
          `arn:aws:bedrock:*:${this.account}:inference-profile/*`,
        ],
      }),
    );

    bucket.grantRead(fn);
    table.grantWriteData(fn);
    facturas.grantWriteData(fn);
    topic.grantPublish(fn);
    bucket.addEventNotification(
      s3.EventType.OBJECT_CREATED,
      new s3n.LambdaDestination(fn),
      { prefix: "hojas/" },
    );
    bucket.addEventNotification(
      s3.EventType.OBJECT_CREATED,
      new s3n.LambdaDestination(fn),
      { prefix: "facturas/" },
    );

    // Página pública de solo lectura (video, diagrama, ejemplos) para la entrega. No sube nada ni invoca al agente.
    const siteBucket = new s3.Bucket(this, "SiteBucket", {
      blockPublicAccess: s3.BlockPublicAccess.BLOCK_ALL,
      enforceSSL: true,
      encryption: s3.BucketEncryption.S3_MANAGED,
      removalPolicy: RemovalPolicy.DESTROY,
      autoDeleteObjects: true,
    });
    const site = new cloudfront.Distribution(this, "SiteCdn", {
      defaultRootObject: "index.html",
      defaultBehavior: {
        origin: origins.S3BucketOrigin.withOriginAccessControl(siteBucket),
        viewerProtocolPolicy: cloudfront.ViewerProtocolPolicy.REDIRECT_TO_HTTPS,
      },
      comment: "Folio demo page - Agent Dash",
    });
    new s3deploy.BucketDeployment(this, "SiteDeploy", {
      sources: [s3deploy.Source.asset(path.join(__dirname, "../../demo/site"))],
      destinationBucket: siteBucket,
      distribution: site,
      memoryLimit: 512,
    });
    new CfnOutput(this, "SiteUrl", { value: `https://${site.distributionDomainName}` });

    const url = fn.addFunctionUrl({ authType: lambda.FunctionUrlAuthType.AWS_IAM });

    new CfnOutput(this, "FunctionName", { value: fn.functionName });
    new CfnOutput(this, "FunctionUrl", { value: url.url });
    new CfnOutput(this, "BucketName", { value: bucket.bucketName });
    new CfnOutput(this, "TableName", { value: table.tableName });
    new CfnOutput(this, "FacturasTableName", { value: facturas.tableName });
    new CfnOutput(this, "TopicArn", { value: topic.topicArn });
  }
}
